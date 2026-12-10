"""
Script to generate the DiskMan application icon.
"""
import os
try:
    from PIL import Image, ImageDraw
except ImportError:  # pragma: no cover - build-time asset helper
    Image = None
    ImageDraw = None


def create_diskman_icon():
    """Create a multi-resolution ICO file for DiskMan."""
    if Image is None or ImageDraw is None:
        raise RuntimeError("Pillow is required to regenerate diskman.ico")
    # Create a high-resolution icon (256x256)
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    
    # Define colors
    bg_color = (45, 127, 234)  # #2d7fea - Blue
    disk_color = (255, 255, 255)  # White
    highlight_color = (200, 220, 255)  # Light blue highlight
    
    # Draw a rounded rectangle background
    margin = int(size * 0.1)
    draw.rounded_rectangle(
        [margin, margin, size - margin, size - margin],
        radius=int(size * 0.2),
        fill=bg_color
    )
    
    # Draw a stylized disk representation
    disk_margin = int(size * 0.25)
    disk_radius = int((size - 2 * disk_margin) / 2)
    
    # Outer ring
    draw.ellipse(
        [disk_margin, disk_margin, size - disk_margin, size - disk_margin],
        outline=disk_color,
        width=int(size * 0.05)
    )
    
    # Inner circle
    inner_margin = int(size * 0.35)
    draw.ellipse(
        [inner_margin, inner_margin, size - inner_margin, size - inner_margin],
        fill=disk_color
    )
    
    # Center hole
    center_margin = int(size * 0.42)
    draw.ellipse(
        [center_margin, center_margin, size - center_margin, size - center_margin],
        fill=bg_color
    )
    
    # Add a small highlight arc
    arc_margin = int(size * 0.32)
    draw.arc(
        [arc_margin, arc_margin, size - arc_margin, size - arc_margin],
        start=30,
        end=150,
        fill=highlight_color,
        width=int(size * 0.08)
    )
    
    # Save as ICO (single size for reliability)
    icon_path = os.path.join(os.path.dirname(__file__), "diskman.ico")
    img.save(icon_path, format="ICO", sizes=[(256, 256)])
    
    print(f"Icon created at: {icon_path}")
    print(f"Icon file size: {os.path.getsize(icon_path)} bytes")

if __name__ == "__main__":
    create_diskman_icon()
