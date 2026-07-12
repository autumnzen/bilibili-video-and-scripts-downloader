from __future__ import annotations

import argparse
import hashlib
import xml.etree.ElementTree as ET
from pathlib import Path

NS = "http://wixtoolset.org/schemas/v4/wxs"
ET.register_namespace("", NS)


def stable_id(prefix: str, value: str) -> str:
    return prefix + hashlib.sha256(value.encode("utf-8")).hexdigest()[:24]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("dist", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    dist = args.dist.resolve()
    files = sorted(path for path in dist.rglob("*") if path.is_file())
    if not files:
        raise SystemExit("app-dist is empty")

    wix = ET.Element(f"{{{NS}}}Wix")
    fragment = ET.SubElement(wix, f"{{{NS}}}Fragment")
    directory_ref = ET.SubElement(fragment, f"{{{NS}}}DirectoryRef", {"Id": "INSTALLFOLDER"})
    directory_nodes: dict[Path, tuple[str, ET.Element]] = {Path("."): ("INSTALLFOLDER", directory_ref)}
    parent_set: set[Path] = set()
    for path in files:
        current = path.relative_to(dist).parent
        while current != Path("."):
            parent_set.add(current)
            current = current.parent
    parents = sorted(parent_set, key=lambda item: (len(item.parts), item.as_posix()))
    for relative_dir in parents:
        parent = relative_dir.parent
        parent_id, parent_node = directory_nodes[parent]
        directory_id = stable_id("D", relative_dir.as_posix())
        node = ET.SubElement(parent_node, f"{{{NS}}}Directory", {"Id": directory_id, "Name": relative_dir.name})
        directory_nodes[relative_dir] = (directory_id, node)

    group = ET.SubElement(fragment, f"{{{NS}}}ComponentGroup", {"Id": "AppFiles"})
    for path in files:
        rel = path.relative_to(dist).as_posix()
        parent = Path(rel).parent
        attributes = {"Id": stable_id("C", rel), "Guid": "*", "Directory": directory_nodes[parent][0]}
        component = ET.SubElement(group, f"{{{NS}}}Component", attributes)
        file_id = "MainExecutable" if path.name == "Bilibili Video and Scripts Downloader.exe" and path.parent == dist else stable_id("F", rel)
        ET.SubElement(component, f"{{{NS}}}File", {"Id": file_id, "Source": str(path), "KeyPath": "yes"})

    webview_relative = Path("_internal/packaging/third_party/webview2-fixed-runtime")
    if webview_relative in directory_nodes:
        acl_component = ET.SubElement(group, f"{{{NS}}}Component", {"Id": "WebView2RuntimeAcl", "Guid": "1CDBD177-D7BA-4D67-A945-82363B283069", "Directory": directory_nodes[webview_relative][0]})
        create_folder = ET.SubElement(acl_component, f"{{{NS}}}CreateFolder")
        ET.SubElement(create_folder, f"{{{NS}}}PermissionEx", {"Sddl": "D:PAI(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;OW)(A;;0x1200a9;;;S-1-15-2-1)(A;;0x1200a9;;;S-1-15-2-2)"})

    args.output.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(wix).write(args.output, encoding="utf-8", xml_declaration=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
