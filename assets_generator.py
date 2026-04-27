import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

def generate_assets():
    svg_path = Path(r"c:\Users\goon\Documents\New folder (25)\diskman\ui\icons\easeus_partition_master_icons.svg")
    output_dir = Path(r"c:\Users\goon\Documents\New folder (25)\diskman\ui\icons\generated")
    output_dir.mkdir(parents=True, exist_ok=True)

    if not svg_path.exists():
        print(f"Error: SVG file not found at {svg_path}")
        return

    # Register namespaces to handle SVG correctly
    ET.register_namespace('', "http://www.w3.org/2000/svg")
    
    try:
        tree = ET.parse(svg_path)
        root = tree.getroot()
    except Exception as e:
        print(f"Error parsing SVG: {e}")
        return

    ns = {'svg': 'http://www.w3.org/2000/svg'}
    
    # Find all nested <svg> elements which represent individual icons
    icons = root.findall('.//svg:svg', ns)
    
    # We also need to find the labels for these icons which are in <text> elements after the icon's container <rect>
    # Since the structure is somewhat flat, we'll iterate through children and group icons with their labels
    
    icon_count = 0
    current_icon_svg = None
    
    # Mapping of labels to generated filenames
    # This is based on the visual structure observed in the SVG file
    icon_map = {
        "Create": "create_partition.svg",
        "Delete": "delete_partition.svg",
        "Format": "format_partition.svg",
        "Resize/Extend": "resize_partition.svg",
        "Merge": "merge_partitions.svg",
        "Split": "split_partition.svg",
        "Copy Partition": "copy_partition.svg",
        "Clone Disk": "clone_disk.svg",
        "Move": "move_partition.svg",
        "OS Migration": "os_migration.svg",
        "Disk Management": "disk_management.svg",
        "Performance": "performance.svg",
        "Active Tasks": "tasks.svg",
        "Disk Converter": "disk_converter.svg",
        "Toolkit": "toolkit.svg",
        "Settings": "settings.svg",
        # Sidebar specific mappings for category headers in the SVG
        "Disk operations": "disk_management.svg",
        "Performance Monitor": "performance.svg",
        "Active Disk Operations": "tasks.svg",
        "Disk converter": "disk_converter.svg"
    }

    # Better approach: Iterate through the SVG content and extract based on structure
    # The SVG has a specific pattern: <rect> (container) -> <svg> (icon) -> <text> (label)
    
    all_elements = list(root)
    for i, elem in enumerate(all_elements):
        if elem.tag.endswith('svg'): # It's an icon SVG
            # Look ahead for the label text
            label = "unknown"
            for j in range(i + 1, min(i + 5, len(all_elements))):
                if all_elements[j].tag.endswith('text'):
                    label = all_elements[j].text
                    if label:
                        label = label.strip()
                        break
            
            if label in icon_map or label != "unknown":
                filename = icon_map.get(label, f"{label.lower().replace(' ', '_')}.svg")
                
                # Create a new SVG file for this icon
                new_root = ET.Element('svg', {
                    'width': elem.get('width', '56'),
                    'height': elem.get('height', '56'),
                    'viewBox': elem.get('viewBox', '0 0 56 56')
                })
                
                # Copy children of the icon SVG to the new SVG
                for child in elem:
                    new_root.append(child)
                
                # Add defs if they exist in the main SVG (for markers, etc.)
                main_defs = root.find('svg:defs', ns)
                if main_defs is not None:
                    new_root.insert(0, main_defs)

                output_path = output_dir / filename
                with open(output_path, 'wb') as f:
                    f.write(ET.tostring(new_root, encoding='utf-8'))
                
                print(f"Generated: {filename} (Label: {label})")
                icon_count += 1

    print(f"\nSuccessfully generated {icon_count} icons in {output_dir}")

if __name__ == "__main__":
    generate_assets()
