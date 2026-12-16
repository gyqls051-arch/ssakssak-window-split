# Third-Party Notices

**싹싹김치 창분할 (SsakKimchi Window Split)** 배포물에는 아래 제3자 소프트웨어가 포함되거나 빌드 도구로 사용됩니다. 본 프로그램 자체는 동봉된 [FREEWARE_LICENSE.txt](FREEWARE_LICENSE.txt)를 따르며, 아래 제3자 구성요소에는 각자의 라이선스가 우선 적용됩니다.

모든 제3자 라이선스 전문은 설치 폴더 및 포터블 배포본의 `LICENSES/` 디렉터리에 원문 그대로 동봉됩니다.

---

## 1. Python 런타임 및 표준 라이브러리
- **라이선스:** Python Software Foundation License Version 2 (`PSF-2.0`)
- **전문 파일:** [LICENSES/PSF-2.0.txt](LICENSES/PSF-2.0.txt)
- **출처:** https://www.python.org/
- **포함 방식:** PyInstaller가 Python 3 인터프리터 및 표준 라이브러리를 `onedir` 번들로 포함.

## 2. PySide6 & shiboken6 (Qt for Python) 및 Qt C++ 런타임 라이브러리
- **라이선스:** GNU Lesser General Public License v3.0 (`LGPL-3.0-only`, dual-licensed upstream as `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`; 본 배포본은 `LGPL-3.0-only` 조건으로 동적 링크/재배포)
- **전문 파일:**
  - [LICENSES/LGPL-3.0.txt](LICENSES/LGPL-3.0.txt) (LGPL v3.0 전문)
  - [LICENSES/GPL-3.0.txt](LICENSES/GPL-3.0.txt) (LGPL v3.0이 추가 허가 형태로 참조하는 GPL v3.0 전문)
- **출처:**
  - Qt for Python / PySide6 / shiboken6: https://code.qt.io/cgit/pyside/pyside-setup.git/
  - Qt 6 프레임워크 소스 및 제3자 고지: https://code.qt.io/ 및 https://doc.qt.io/qt-6/licenses-used-in-qt.html
- **버전:** `PySide6==6.11.1`, `shiboken6==6.11.1` (Qt 6.x)
- **사용 및 배포 방식:** 설치본(`SsakKimchiWindowSplit-Setup.exe`)과 포터블 배포본(`SsakKimchiWindowSplit-Portable.zip`) 모두 단일 실행 파일(onefile)이 아닌 **디렉터리 배포(onedir)** 형태로 제공되며, PySide6/shiboken6/Qt 구성요소는 `_internal/` 디렉터리 내 동적 라이브러리(`.pyd`/`.dll`) 형태로 동적 로드됩니다(정적 링크 없음).
- **LGPLv3 사용자 권리:** 사용자는 설치 디렉터리 또는 포터블 압축 해제 폴더의 `_internal/PySide6/`, `_internal/shiboken6/` 내 동적 라이브러리(`.pyd`/`.dll`)를 호환 가능한 다른 버전으로 직접 교체하여 실행할 수 있습니다.
- **Qt 내부 제3자 구성요소:** Qt 6 런타임 내부에는 PCRE2, HarfBuzz, FreeType, libpng, zlib, Double Conversion 등 허용적 오픈소스 라이브러리(BSD/MIT/Zlib 등)가 포함될 수 있으며, 상세 목록은 공식 Qt 문서(https://doc.qt.io/qt-6/licenses-used-in-qt.html)를 따릅니다.

## 3. PyInstaller (빌드 도구)
- **라이선스:** GNU General Public License v2+ with Bootloader Exception
- **전문 파일:** [LICENSES/PYINSTALLER-COPYING.txt](LICENSES/PYINSTALLER-COPYING.txt)
- **출처:** https://pyinstaller.org/
- **포함 방식:** Windows `onedir` 패키징 빌드 도구로 사용되며, PyInstaller 부트로더 예외 조항(Bootloader Exception)에 따라 빌드 산출물 본체에 GPL이 전파되지 않습니다.

## 4. Inno Setup (Windows 설치 프로그램 빌드 도구)
- **라이선스:** Inno Setup License (Modified BSD-3)
- **출처:** https://jrsoftware.org/isinfo.php
- **포함 방식:** Windows 설치 파일(`SsakKimchiWindowSplit-Setup.exe`) 패키징용으로만 사용.

## 5. OpenSSL
- **라이선스:** Apache License 2.0 (`Apache-2.0`)
- **출처:** https://www.openssl.org/
- **포함 방식:** Python 3 표준 라이브러리(`ssl` / HTTPS 업데이트·프로모 확인)에 의해 `libssl-3.dll`, `libcrypto-3.dll` 등 동적 라이브러리 형태로 `_internal/` 디렉터리에 포함.

## 6. Mesa 3D (`opengl32sw.dll`)
- **라이선스:** MIT License (`MIT`)
- **출처:** https://www.mesa3d.org/ 및 https://docs.mesa3d.org/license.html
- **포함 방식:** Qt 6 / PySide6 Windows 배포본에 소프트웨어 OpenGL 폴백 렌더링용 `opengl32sw.dll`이 `_internal/PySide6/` 디렉터리에 동적 라이브러리 형태로 포함.

## 7. Pretendard 1.3.9 (글꼴)
- **라이선스:** SIL Open Font License 1.1 (`OFL-1.1`)
- **전문 파일:** [LICENSES/PRETENDARD-OFL-1.1.txt](LICENSES/PRETENDARD-OFL-1.1.txt)
- **저작권:** Copyright (c) 2021, Kil Hyung-jin
- **출처:** https://github.com/orioncactus/pretendard
- **포함 방식:** `PretendardVariable.ttf` 를 고치지 않고 `_internal/app/assets/` 에 넣어 앱 안에서만 씁니다. Windows 에 설치하지 않습니다.
