from setuptools import setup, find_packages

setup(
    name="diskman",
    version="0.1.0",
    packages=find_packages(),
    install_requires=[
        'PyQt5>=5.15.0',
        'psutil>=5.8.0',
        'wmi>=1.5.1',
        'pywin32>=300; sys_platform == "win32"',
    ],
    python_requires='>=3.8',
)
