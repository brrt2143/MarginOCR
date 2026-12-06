#!/bin/sh
set -eu

destination="${1:?indica el directorio de activos OCR}/tessdata"
revision=65727574dfcd264acbb0c3e07860e4e9e9b22185
mkdir -p "$destination"

download() {
    file=$1
    checksum=$2
    target="$destination/$file"
    if printf '%s  %s\n' "$checksum" "$target" | sha256sum -c --status; then
        return
    fi
    curl --fail --silent --show-error --location --retry 2         "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/$revision/$file"         -o "$target.part"
    printf '%s  %s\n' "$checksum" "$target.part" | sha256sum -c
    mv "$target.part" "$target"
}

download eng.traineddata 7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2
download spa.traineddata 6f2e04d02774a18f01bed44b1111f2cd7f3ba7ac9dc4373cd3f898a40ea6b464
download LICENSE cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30
