from importlib.metadata import distributions
from pathlib import Path

dest = Path("build/notices")
dest.mkdir(parents=True, exist_ok=True)
with (dest / "packages.txt").open("w", encoding="utf8") as out:
    for dist in distributions():
        name = dist.metadata["Name"]
        license_name = (
            dist.metadata.get("License-Expression")
            or dist.metadata.get("License")
            or "review metadata"
        )
        print(name, dist.version, license_name, file=out)
        for file in dist.files or []:
            if ".dist-info" in str(file) and file.name.lower().startswith(
                ("license", "copying", "notice")
            ):
                (dest / (name + "-" + file.name)).write_bytes(file.read_binary())
