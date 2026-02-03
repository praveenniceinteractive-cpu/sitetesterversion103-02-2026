
import os

TEMPLATES_DIR = r"c:\Users\user\OneDrive\Desktop\siteroutes\templates"

LOREM_LINK = """
        <a href="/lorem-check" class="nav-item">
            <img src="/static/svg/lorem.svg" class="icon" alt="">
            <span>Lorem Check</span>
        </a>"""

SEARCH_MARKER = '<span>XML Sitemaps</span>\n        </a>'

def update_files():
    count = 0
    for filename in os.listdir(TEMPLATES_DIR):
        if not filename.endswith(".html"):
            continue
            
        filepath = os.path.join(TEMPLATES_DIR, filename)
        
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()
            
        if "Lorem Check" in content:
            print(f"Skipping {filename} (already has link)")
            continue
            
        if SEARCH_MARKER in content:
            # Try to match indentation
            # We assume standard formatting or just insert.
            # HTML is forgiving on whitespace.
            
            new_content = content.replace(SEARCH_MARKER, SEARCH_MARKER + LOREM_LINK)
            
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(new_content)
            print(f"Updated {filename}")
            count += 1
        else:
            # Try simpler marker if whitespace differs
            simple_marker = '<span>XML Sitemaps</span>'
            if simple_marker in content:
                # Find the closing </a>
                idx = content.find(simple_marker)
                end_a = content.find('</a>', idx)
                if end_a != -1:
                    insertion_point = end_a + 4
                    new_content = content[:insertion_point] + LOREM_LINK + content[insertion_point:]
                    with open(filepath, "w", encoding="utf-8") as f:
                        f.write(new_content)
                    print(f"Updated {filename} (fuzzy match)")
                    count += 1
                else:
                    print(f"Could not find closing tag in {filename}")
            else:
                print(f"Marker not found in {filename}")

    print(f"Total updated: {count}")

if __name__ == "__main__":
    update_files()
