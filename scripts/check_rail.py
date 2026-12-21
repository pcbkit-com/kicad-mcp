"""Check the teaching example with Python and a KiCad XML netlist. No pcbkit dependency."""

import sys
from xml.etree import ElementTree


def connection(filename):
    nets = {}
    for net in ElementTree.parse(filename).findall("nets/net"):
        for node in net.findall("node"):
            pin = node.attrib["ref"] + "." + node.attrib["pin"]
            name = net.attrib["name"]
            if nets.setdefault(pin, name) != name:
                raise ValueError(f"Ambiguous pin {pin}")
    source, load = nets["U1.2"], nets["U2.8"]
    print(f"U1.2 {source}   U2.8 {load}")
    return bool(source and source == load and not source.startswith("unconnected-"))


if __name__ == "__main__":
    try:
        sys.exit(0 if connection(sys.argv[1]) else 1)
    except (IndexError, KeyError, ValueError, OSError, ElementTree.ParseError) as exc:
        print(f"Expected a KiCad XML export of the example circuit ({exc})", file=sys.stderr)
        sys.exit(2)
