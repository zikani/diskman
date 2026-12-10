const http = require('http');
const net = require('net');
const fs = require('fs');
const path = require('path');
const { spawn, spawnSync } = require('child_process');

const PORT = 3000;
const DISPLAY = ':99';
const VNC_PORT = 5900;
const WS_PORT = 6080;
const NOVNC_DIR = '/usr/share/novnc';

const MIME_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
};

const children = [];
let shuttingDown = false;
let desktopReady = false;
let installStatus = 'Checking runtime dependencies...';

function hasCmd(cmd) {
  const res = spawnSync('which', [cmd], { stdio: 'ignore' });
  return res.status === 0;
}

function hasPythonDeps() {
  const res = spawnSync('python3', ['-c', 'import PyQt5.QtWidgets, PyQt5.QtSvg, psutil'], { stdio: 'ignore' });
  return res.status === 0;
}

function runtimeReady() {
  return (
    hasCmd('Xvfb') &&
    hasCmd('openbox') &&
    hasCmd('x11vnc') &&
    hasCmd('websockify') &&
    fs.existsSync(NOVNC_DIR) &&
    hasPythonDeps()
  );
}

function runCmdAsync(cmd, args, env) {
  return new Promise((resolve) => {
    const proc = spawn(cmd, args, { env, stdio: 'inherit' });
    children.push(proc);
    proc.on('exit', (code) => resolve(code ?? 1));
    proc.on('error', () => resolve(1));
  });
}

async function ensureRuntimeDependenciesAsync() {
  if (runtimeReady()) {
    installStatus = 'Runtime ready';
    return true;
  }

  installStatus = 'Installing X11, noVNC, and PyQt5 runtime packages...';
  console.log('[diskman] Installing missing X11 / noVNC / PyQt5 runtime packages...');
  const pkgs = [
    'xvfb', 'openbox', 'x11vnc', 'websockify', 'novnc',
    'python3-pyqt5', 'python3-pyqt5.qtsvg', 'python3-psutil',
    'fonts-dejavu-core', 'libxkbcommon-x11-0', 'libxcb-xinerama0',
    'libxcb-icccm4', 'libxcb-image0', 'libxcb-keysyms1',
    'libxcb-render-util0', 'libgl1',
  ];
  const env = { ...process.env, DEBIAN_FRONTEND: 'noninteractive' };
  await runCmdAsync('apt-get', ['update'], env);
  if (shuttingDown) return false;
  let status = await runCmdAsync('apt-get', ['install', '-y', '--no-install-recommends', ...pkgs], env);
  if (status !== 0 && !shuttingDown) {
    await runCmdAsync('dpkg', ['--configure', '-a'], env);
    status = await runCmdAsync('apt-get', ['install', '-y', '-f', '--no-install-recommends', ...pkgs], env);
  }
  if (status !== 0) {
    console.error('[diskman] Warning: apt-get install exited with status', status);
    installStatus = `Dependency setup failed (exit ${status})`;
    return false;
  }
  installStatus = 'Runtime ready';
  return true;
}

function cleanupDisplayLock() {
  for (const cmd of ['Xvfb :99', `rfbport ${VNC_PORT}`, `127.0.0.1:${WS_PORT}`]) {
    try {
      spawnSync('pkill', ['-f', cmd], { stdio: 'ignore' });
    } catch (_) {}
  }
  for (const lockFile of ['/tmp/.X99-lock', '/tmp/.X11-unix/X99']) {
    try {
      if (fs.existsSync(lockFile)) {
        fs.unlinkSync(lockFile);
      }
    } catch (_) {}
  }
}

function spawnProc(cmd, args, options = {}) {
  const proc = spawn(cmd, args, {
    stdio: ['ignore', 'pipe', 'pipe'],
    ...options,
  });
  children.push(proc);
  proc.on('error', (err) => {
    console.error(`[${cmd}] failed to start: ${err.message}`);
  });
  proc.stdout.on('data', (d) => process.stdout.write(`[${cmd}] ${d}`));
  proc.stderr.on('data', (d) => process.stderr.write(`[${cmd}] ${d}`));
  return proc;
}

let httpServer = null;

function shutdown() {
  if (shuttingDown) return;
  shuttingDown = true;
  if (httpServer) {
    try {
      httpServer.close();
    } catch (_) {}
  }
  for (const proc of children) {
    try {
      if (!proc.killed) proc.kill('SIGTERM');
    } catch (_) {}
  }
  setTimeout(() => {
    for (const proc of children) {
      try {
        if (proc.exitCode === null) proc.kill('SIGKILL');
      } catch (_) {}
    }
    setTimeout(() => process.exit(0), 100);
  }, 250);
}

process.on('SIGINT', shutdown);
process.on('SIGTERM', shutdown);
process.on('SIGHUP', shutdown);

async function startDesktopStack() {
  const ok = await ensureRuntimeDependenciesAsync();
  if (!ok || shuttingDown) return;

  cleanupDisplayLock();
  const runtimeDir = `/tmp/runtime-${typeof process.getuid === 'function' ? process.getuid() : 'diskman'}`;
  try {
    fs.mkdirSync(runtimeDir, { recursive: true, mode: 0o700 });
  } catch (_) {}

  const displayEnv = {
    ...process.env,
    DISPLAY,
    QT_X11_NO_MITSHM: '1',
    PYTHONUNBUFFERED: '1',
    XDG_RUNTIME_DIR: runtimeDir,
  };

  spawnProc('Xvfb', [DISPLAY, '-screen', '0', '1280x800x24', '-ac']);

  setTimeout(() => {
    if (shuttingDown) return;
    spawnProc('openbox', [], { env: displayEnv });

    spawnProc('x11vnc', [
      '-display',
      DISPLAY,
      '-forever',
      '-shared',
      '-nopw',
      '-rfbport',
      String(VNC_PORT),
      '-noxdamage',
      '-quiet',
    ]);

    spawnProc('websockify', [`127.0.0.1:${WS_PORT}`, `127.0.0.1:${VNC_PORT}`]);

    const waitForWsReady = (attempts = 0) => {
      if (shuttingDown) return;
      const sock = net.connect(WS_PORT, '127.0.0.1', () => {
        sock.destroy();
        desktopReady = true;
      });
      sock.on('error', () => {
        sock.destroy();
        if (attempts < 30) {
          setTimeout(() => waitForWsReady(attempts + 1), 200);
        } else {
          desktopReady = true;
        }
      });
    };
    waitForWsReady();

    const launchApp = () => {
      if (shuttingDown) return;
      const appProc = spawnProc('python3', ['main.py'], {
        env: displayEnv,
        cwd: __dirname,
      });
      appProc.on('exit', (code) => {
        if (!shuttingDown) {
          console.log(`[diskman] exited with code ${code}; restarting in 1.5s...`);
          setTimeout(launchApp, 1500);
        }
      });
    };

    setTimeout(launchApp, 700);
  }, 600);
}

function escapeHtml(value) {
  return String(value || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function renderBootPage() {
  return `<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>DiskMan Desktop Starting...</title>
  <meta http-equiv="refresh" content="3">
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; background: #f8fafc; color: #1e293b; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; }
    .card { background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 28px 36px; text-align: center; box-shadow: 0 4px 16px rgba(15,23,42,0.06); }
    h1 { font-size: 18px; margin: 0 0 8px; color: #0f172a; }
    p { font-size: 13px; color: #64748b; margin: 0; }
  </style>
</head>
<body>
  <div class="card">
    <h1>Starting DiskMan Desktop</h1>
    <p>${escapeHtml(installStatus)}</p>
  </div>
</body>
</html>`;
}

function renderReadyRedirectPage() {
  const target = '/vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=1000&path=websockify';
  return `<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>DiskMan Desktop</title>
  <meta http-equiv="refresh" content="0;url=${target}">
  <script>window.location.replace(${JSON.stringify(target)});</script>
</head>
<body></body>
</html>`;
}

function startHttpProxyServer() {
  const server = http.createServer((req, res) => {
    const reqUrl = (req.url || '/').split('?')[0];

    if (!desktopReady || !fs.existsSync(NOVNC_DIR)) {
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-cache' });
      res.end(renderBootPage());
      return;
    }

    if (reqUrl === '/' || reqUrl === '/index.html') {
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-cache' });
      res.end(renderReadyRedirectPage());
      return;
    }

    let decodedPath;
    try {
      decodedPath = decodeURIComponent(reqUrl);
    } catch (_) {
      res.writeHead(400);
      res.end('Bad Request');
      return;
    }

    const novncRoot = path.resolve(NOVNC_DIR);
    const relativeReq = decodedPath.replace(/^[/\\]+/, '');
    const filePath = path.resolve(novncRoot, relativeReq);

    if (filePath !== novncRoot && !filePath.startsWith(novncRoot + path.sep)) {
      res.writeHead(403);
      res.end('Forbidden');
      return;
    }

    fs.stat(filePath, (err, stats) => {
      if (err || !stats.isFile()) {
        res.writeHead(404);
        res.end('Not Found');
        return;
      }
      const ext = path.extname(filePath).toLowerCase();
      res.writeHead(200, {
        'Content-Type': MIME_TYPES[ext] || 'application/octet-stream',
        'Cache-Control': 'no-cache',
      });
      fs.createReadStream(filePath).pipe(res);
    });
  });

  server.on('upgrade', (req, clientSocket, head) => {
    const upstream = net.connect(WS_PORT, '127.0.0.1', () => {
      let reqHeaders = `${req.method} ${req.url} HTTP/${req.httpVersion}\r\n`;
      for (let i = 0; i < req.rawHeaders.length; i += 2) {
        reqHeaders += `${req.rawHeaders[i]}: ${req.rawHeaders[i + 1]}\r\n`;
      }
      reqHeaders += '\r\n';
      upstream.write(reqHeaders);
      if (head && head.length) {
        upstream.write(head);
      }
      upstream.pipe(clientSocket);
      clientSocket.pipe(upstream);
    });

    upstream.on('error', () => {
      try {
        clientSocket.destroy();
      } catch (_) {}
    });
    clientSocket.on('error', () => {
      try {
        upstream.destroy();
      } catch (_) {}
    });
  });

  httpServer = server;
  let listenRetries = 0;

  server.on('error', (err) => {
    if (err && err.code === 'EADDRINUSE' && listenRetries < 10 && !shuttingDown) {
      listenRetries += 1;
      console.warn(`[diskman] Port ${PORT} busy, retrying bind (${listenRetries}/10)...`);
      setTimeout(() => {
        if (!shuttingDown) server.listen(PORT, '0.0.0.0');
      }, 300);
      return;
    }
    console.error('[diskman] HTTP server error:', err.message);
    process.exit(1);
  });

  server.listen(PORT, '0.0.0.0', () => {
    console.log(`DiskMan noVNC server listening on http://0.0.0.0:${PORT}`);
  });
}

// Bind port 3000 immediately so dev server health checks pass while desktop dependencies boot
startHttpProxyServer();
startDesktopStack();
