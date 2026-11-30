from setuptools import setup, find_packages

setup(
    name="diskman",
    version="1.0.0",
    description="DiskMan - Cross-platform Disk and Partition Manager built with Python and PyQt5",
    license="MIT",
    packages=find_packages(),
    install_requires=[
        'PyQt5>=5.15.0',
        'psutil>=5.8.0',
        'wmi>=1.5.1; sys_platform == "win32"',
        'pywin32>=300; sys_platform == "win32"',
    ],
    entry_points={
        'console_scripts': [
            'diskman=main:main',
        ],
    },
    python_requires='>=3.8',
)
