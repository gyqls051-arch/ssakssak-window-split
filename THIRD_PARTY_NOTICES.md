# Third-Party Notices

**싹싹창분할 (SsakKimchi Window Split)** 배포물에는 아래 제3자 소프트웨어가 포함되거나 빌드 도구로 사용됩니다. 본 프로그램 자체는 동봉된 [FREEWARE_LICENSE.txt](FREEWARE_LICENSE.txt)를 따르며, 아래 제3자 구성요소에는 각자의 라이선스가 우선 적용됩니다.

모든 제3자 라이선스 전문은 설치 폴더 및 포터블 배포본의 `LICENSES/` 디렉터리에 원문 그대로 동봉됩니다.

---

## 1. Python 런타임 및 표준 라이브러리
- **라이선스:** Python Software Foundation License Version 2 (`PSF-2.0`)
- **전문 파일:** [LICENSES/PSF-2.0.txt](LICENSES/PSF-2.0.txt)
- **버전:** CPython 3.13.17
- **출처:** https://www.python.org/
- **소스:** https://www.python.org/ftp/python/3.13.17/Python-3.13.17.tar.xz
- **함께 든 구성요소:** bzip2 1.0.8, libffi 3.4.4, zlib 1.3.1, XZ(liblzma) 5.2.5(퍼블릭 도메인), libmpdec 4.0.0, Expat 2.8.5 등. 라이선스 원문은 [LICENSES/PSF-2.0.txt](LICENSES/PSF-2.0.txt) 와 [LICENSES/PYTHON-INCORPORATED.txt](LICENSES/PYTHON-INCORPORATED.txt)
- **포함 방식:** PyInstaller가 Python 3 인터프리터 및 표준 라이브러리를 `onedir` 번들로 포함.

## 2. PySide6 & shiboken6 (Qt for Python) 및 Qt C++ 런타임 라이브러리
- **라이선스:** GNU Lesser General Public License v3.0 (`LGPL-3.0-only`, dual-licensed upstream as `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`; 본 배포본은 `LGPL-3.0-only` 조건으로 동적 링크/재배포)
- **전문 파일:**
  - [LICENSES/LGPL-3.0.txt](LICENSES/LGPL-3.0.txt) (LGPL v3.0 전문)
  - [LICENSES/GPL-3.0.txt](LICENSES/GPL-3.0.txt) (LGPL v3.0이 추가 허가 형태로 참조하는 GPL v3.0 전문)
- **버전:** PySide6 6.11.1, shiboken6 6.11.1, Qt 6.11.1 (고치지 않은 공식 배포본)
- **저작권:** Copyright (C) The Qt Company Ltd. and other contributors.
- **소스 받는 곳 (이 배포본과 같은 버전):**
  - PySide6 / shiboken6: https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.11.1-src/pyside-setup-everywhere-src-6.11.1.tar.xz
  - Qt Base (Core, Gui, Widgets, Network, OpenGL): https://download.qt.io/official_releases/qt/6.11/6.11.1/submodules/qtbase-everywhere-src-6.11.1.tar.xz
  - Qt SVG: https://download.qt.io/official_releases/qt/6.11/6.11.1/submodules/qtsvg-everywhere-src-6.11.1.tar.xz
  - Qt Image Formats: https://download.qt.io/official_releases/qt/6.11/6.11.1/submodules/qtimageformats-everywhere-src-6.11.1.tar.xz
  - Qt Translations: https://download.qt.io/official_releases/qt/6.11/6.11.1/submodules/qttranslations-everywhere-src-6.11.1.tar.xz
- **사용 및 배포 방식:** 설치본(`SsakKimchiWindowSplit-Setup.exe`)과 포터블 배포본(`SsakKimchiWindowSplit-Portable.zip`) 모두 단일 실행 파일(onefile)이 아닌 **디렉터리 배포(onedir)** 형태로 제공되며, PySide6/shiboken6/Qt 구성요소는 `_internal/` 디렉터리 내 동적 라이브러리(`.pyd`/`.dll`) 형태로 동적 로드됩니다(정적 링크 없음).
- **LGPLv3 사용자 권리:** 사용자는 설치 디렉터리 또는 포터블 압축 해제 폴더의 `_internal/PySide6/`, `_internal/shiboken6/` 내 동적 라이브러리(`.pyd`/`.dll`)를 호환 가능한 다른 버전으로 직접 교체하여 실행할 수 있습니다.
- **교체와 분석:** 위 LGPL 라이브러리를 고친 것으로 바꿔 쓰거나, 그 수정본을 디버깅하려고 역분석하는 것은 본 프로그램의 라이선스가 막지 않습니다.
- **Qt 안에 든 제3자 구성요소:** zlib, libpng, libjpeg-turbo, FreeType, HarfBuzz, PCRE2, libtiff, libwebp, double-conversion 등. 저작권 표시와 라이선스 원문은 [LICENSES/QT-THIRD-PARTY.txt](LICENSES/QT-THIRD-PARTY.txt)
- This software is based in part on the work of the Independent JPEG Group.
- Portions of this software are copyright (c) The FreeType Project (www.freetype.org). All rights reserved.

---

## 3. PyInstaller (빌드 도구)
- **라이선스:** GNU General Public License v2+ with Bootloader Exception
- **전문 파일:** [LICENSES/PYINSTALLER-COPYING.txt](LICENSES/PYINSTALLER-COPYING.txt)
- **출처:** https://pyinstaller.org/
- **포함 방식:** Windows `onedir` 패키징 빌드 도구로 사용되며, PyInstaller 부트로더 예외 조항(Bootloader Exception)에 따라 빌드 산출물 본체에 GPL이 전파되지 않습니다.

## 4. Inno Setup (Windows 설치 프로그램 빌드 도구)
- **라이선스:** Inno Setup License (Modified BSD-3)
- **출처:** https://jrsoftware.org/isinfo.php
- **포함 방식:** Windows 설치 파일(`SsakKimchiWindowSplit-Setup.exe`) 패키징용으로만 사용.

## 5. OpenSSL 3.5.9
- **라이선스:** Apache License 2.0 (`Apache-2.0`)
- **전문 파일:** [LICENSES/PSF-2.0.txt](LICENSES/PSF-2.0.txt) 안의 Apache License 2.0 전문
- **소스:** https://github.com/openssl/openssl/releases/download/openssl-3.5.9/openssl-3.5.9.tar.gz
- **포함 방식:** Python 의 `ssl` (HTTPS 업데이트 확인)이 쓰는 `libssl-3.dll`, `libcrypto-3.dll` 을 `_internal/` 에 포함.

## 6. Microsoft Visual C++ 런타임 / Universal CRT
- **라이선스:** Microsoft Distributable Code (전문: [LICENSES/PSF-2.0.txt](LICENSES/PSF-2.0.txt) 의 Windows 추가 조건)
- **포함 방식:** `VCRUNTIME140*.dll`, `MSVCP140*.dll`, `ucrtbase.dll`, `api-ms-win-*.dll` 을 고치지 않고 포함.

## 7-1. cryptography 51.0.1 · cffi 2.1.1 · pycparser 3.12 (앱 안 업데이트의 서명 확인)
- **라이선스:** cryptography `Apache-2.0 OR BSD-3-Clause`(전문: [LICENSES/CRYPTOGRAPHY-APACHE-2.0.txt](LICENSES/CRYPTOGRAPHY-APACHE-2.0.txt), [LICENSES/CRYPTOGRAPHY-BSD-3.txt](LICENSES/CRYPTOGRAPHY-BSD-3.txt)) · cffi `MIT-0`([LICENSES/CFFI-LICENSE.txt](LICENSES/CFFI-LICENSE.txt)) · pycparser `BSD-3-Clause`([LICENSES/PYCPARSER-BSD-3.txt](LICENSES/PYCPARSER-BSD-3.txt))
- **출처:** https://pypi.org/project/cryptography/ · https://pypi.org/project/cffi/ · https://pypi.org/project/pycparser/
- **포함 방식:** 고치지 않은 공식 배포본을 `_internal/` 에 포함. 새 버전 안내 파일의 Ed25519 서명 확인에만 쓴다.

---

## 7. Pretendard 1.3.9 (글꼴)
- **라이선스:** SIL Open Font License 1.1 (`OFL-1.1`)
- **전문 파일:** [LICENSES/PRETENDARD-OFL-1.1.txt](LICENSES/PRETENDARD-OFL-1.1.txt)
- **저작권:** Copyright (c) 2021, Kil Hyung-jin
- **출처:** https://github.com/orioncactus/pretendard
- **포함 방식:** `PretendardVariable.ttf` 를 고치지 않고 `_internal/app/assets/` 에 넣어 앱 안에서만 씁니다. Windows 에 설치하지 않습니다.
