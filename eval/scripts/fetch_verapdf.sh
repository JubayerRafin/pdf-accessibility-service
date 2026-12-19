#!/usr/bin/env bash
# Fetch the veraPDF CLI jars from Maven Central into eval/.cache/verapdf and print the command to use.
set -euo pipefail
VERSION="${VERAPDF_VERSION:-1.30.4}"
DEST="$(cd "$(dirname "$0")/.." && pwd)/.cache/verapdf"
mkdir -p "$DEST"
cat > "$DEST/pom.xml" <<POM
<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion>
<groupId>local</groupId><artifactId>verapdf-cli</artifactId><version>1</version>
<dependencies><dependency><groupId>org.verapdf.apps</groupId><artifactId>cli</artifactId>
<version>${VERSION}</version></dependency></dependencies></project>
POM
mvn -q -f "$DEST/pom.xml" dependency:copy-dependencies -DoutputDirectory="$DEST/lib"
cat > "$DEST/verapdf" <<SH
#!/bin/sh
exec java -Xmx1g -cp "$DEST/lib/*" org.verapdf.apps.GreenfieldCliWrapper "\$@" 2>/dev/null
SH
chmod +x "$DEST/verapdf"
echo "$DEST/verapdf"
