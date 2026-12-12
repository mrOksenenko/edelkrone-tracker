"""Read-only scan: lists every edelkrone unit in Bluetooth range. Moves nothing."""
import json
import edelkrone

print("edelkrone SDK", edelkrone.__version__)
print("Scanning for 10 seconds...\n")

units = edelkrone.discover(seconds=10.0)
if not units:
    print("No units found. Check: power on, phone app closed, Bluetooth permission for Terminal.")
for unit in units:
    print(json.dumps(unit.to_json() if hasattr(unit, "to_json") else str(unit), indent=2, default=str))

print(f"\nFound {len(units)} unit(s).")
