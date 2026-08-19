#!/usr/bin/env bash
# Builds a standalone macOS .app bundle in dist/FigureCreator.app
set -euo pipefail
cd "$(dirname "$0")"

# Reuse the shared venv one level up (created for v1); fall back to a local one.
if [ -f ../venv/bin/activate ]; then
    source ../venv/bin/activate
elif [ -f venv/bin/activate ]; then
    source venv/bin/activate
else
    echo "가상환경을 찾을 수 없습니다. 먼저 만들어 주세요:"
    echo "  python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt"
    exit 1
fi

# Install packaging tools only when the selected environment does not have them.
if ! python -c 'import PyInstaller, PIL' >/dev/null 2>&1; then
    python -m pip install pyinstaller pillow
fi

manual_ko="output/pdf/Figure_Creator_v7_Manual_KO.pdf"
manual_en="output/pdf/Figure_Creator_v7_Manual_EN.pdf"
if [ ! -f "$manual_ko" ] || [ ! -f "$manual_en" ]; then
    echo "한글/영문 PDF 매뉴얼이 없습니다. output/pdf를 먼저 확인해 주세요."
    exit 1
fi

rm -rf build dist
pyinstaller --windowed --noconfirm --name "FigureCreator" \
    --icon resources/AppIcon.icns \
    --osx-bundle-identifier "com.wonyoungchoi.figurecreator" \
    --add-data "$manual_ko:manuals" \
    --add-data "$manual_en:manuals" \
    main.py

mkdir -p dist/Manuals
cp "$manual_ko" "$manual_en" dist/Manuals/

# Website-ready downloads. ditto preserves the macOS app-bundle structure,
# executable permissions, and resource metadata better than a generic zipper.
mkdir -p release
ditto -c -k --sequesterRsrc --keepParent \
    dist/FigureCreator.app release/FigureCreator-v7-macOS-AppleSilicon.zip
cp "$manual_ko" "$manual_en" release/

echo ""
echo "빌드 완료: dist/FigureCreator.app"
echo "매뉴얼: dist/Manuals/"
echo "웹 배포 파일: release/"
echo "Applications 폴더로 복사하려면: cp -R dist/FigureCreator.app /Applications/"
