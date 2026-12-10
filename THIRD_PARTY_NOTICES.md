# 외부 구성요소와 자료

이 저장소의 자체 코드는 [MIT 라이선스](LICENSE)로 공개합니다. 외부 모델·프로그램·글꼴·사용자가 넣는 자료의 권리를 이 라이선스가 대체하지 않습니다.

| 구성요소 | 용도 | 원문과 라이선스 확인 |
|---|---|---|
| CPython 임베디드 배포 | 별도 설치 없는 Windows 앱 실행 | [공식 배포](https://www.python.org/downloads/release/python-31317/), 배포 폴더의 runtime/python/LICENSE.txt |
| Microsoft Visual C++ Runtime | whisper.cpp·llama.cpp 실행 DLL | [Microsoft 공식 런타임 약관](https://visualstudio.microsoft.com/license-terms/vs2022-cruntime/), 첫 실행에 내려받는 패키지의 한국어·영어 약관을 runtime/vc에 보존 |
| whisper.cpp | PC 내부 음성 인식 | [소스 및 MIT 라이선스](https://github.com/ggml-org/whisper.cpp) |
| Whisper 모델 | 한국어 음성 인식 가중치 | [원본 모델](https://github.com/openai/whisper), [변환 모델](https://huggingface.co/ggerganov/whisper.cpp) |
| llama.cpp | PC 내부 언어 모델 실행 | [소스 및 MIT 라이선스](https://github.com/ggml-org/llama.cpp) |
| Qwen3 4B | 제작·검수 판단 모델 | [모델 카드 및 Apache-2.0 라이선스](https://huggingface.co/Qwen/Qwen3-4B-GGUF) |
| FFmpeg / imageio-ffmpeg | 영상·음성 변환과 렌더 | [FFmpeg 라이선스](https://ffmpeg.org/legal.html), [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg) |
| React / Vite / TypeScript | 로컬 웹 화면 | [React](https://github.com/facebook/react), [Vite](https://github.com/vitejs/vite), [TypeScript](https://github.com/microsoft/TypeScript) |
| FastAPI / Uvicorn / Pydantic | 로컬 서버와 입력 검증 | 각 패키지에 포함된 라이선스 및 Python 의존성 목록 참조 |
| Pillow / NumPy / pypdf | 그래픽·음향 분석·문서 읽기 | 각 패키지에 포함된 라이선스 및 Python 의존성 목록 참조 |
| tesserocr / Tesseract / tessdata_fast | PC 내부 한국어·영어 화면 글자 보조 인식 | [tesserocr](https://github.com/sirfz/tesserocr), [Tesseract](https://github.com/tesseract-ocr/tesseract), [언어 데이터](https://github.com/tesseract-ocr/tessdata_fast) |

## 실행 도구와 모델

- 모델과 실행 도구 바이너리를 Git 저장소에 포함하지 않습니다. 별도 설치 도구가 공식 배포처에서 내려받고 SHA-256을 확인합니다.
- Visual C++ 14.44.35211.0 구성요소는 앱 ZIP에 재배포하지 않습니다. 각 PC가 첫 실행에 Microsoft 공식 패키지를 직접 내려받고 고정 해시를 확인합니다. Windows 기본 `expand.exe`로 지정 CAB·DLL·약관만 풀며 EXE·MSI 설치 프로그램을 실행하지 않습니다. 검증한 DLL을 앱 내부 실행 파일 옆에 두고 System32·시스템 PATH·레지스트리를 변경하지 않습니다. [앱 내부 배치 안내](https://learn.microsoft.com/en-us/cpp/windows/choosing-a-deployment-method?view=msvc-170)에 따라 앱 개발자가 이 DLL의 버전·보안 갱신을 관리합니다. 자동 갱신을 제공한다고 표시하지 않습니다.
- Windows 앱 ZIP에는 공식 Python 임베디드 배포와 고정된 Python wheel 패키지를 포함합니다. Python LICENSE.txt, 각 패키지의 dist-info 라이선스 파일, portable-build.json의 정확한 버전·다운로드 출처를 함께 제공합니다. FFmpeg 바이너리는 앱 ZIP에 넣지 않고 첫 실행 시 공식 imageio-ffmpeg wheel에서 자동 다운로드·검증합니다.
- FFmpeg의 적용 라이선스는 실제 빌드 옵션에 따라 달라집니다. libx264 등을 포함한 빌드는 GPL 구성요소를 포함할 수 있습니다. FFmpeg를 별도로 재배포할 때는 해당 빌드의 고지와 정확한 대응 소스 제공 조건을 확인해야 합니다.
- 영상의 글꼴은 각 PC의 시스템 글꼴을 사용합니다. Windows의 맑은 고딕 파일을 이 저장소에 복제하지 않습니다. 편집 화면의 브랜드 제목은 East Sea Dokdo를 줄인 StudioBrush-Brand.woff2를 사용하며 `app/public/assets/brand/fonts/OFL.txt`에 SIL OFL을 함께 제공합니다.
- 빌드된 웹 화면을 포함하는 배포 ZIP에는 React·React DOM·Scheduler·Lucide의 고지를 `licenses/web-ui/`에 함께 제공합니다. 자체 코드의 저작자 표시가 이들 외부 코드의 저작권 표시를 대체하지 않습니다.

## 영상·사진·문서·음원

- 사용자는 입력 자료와 영상 속 인물·로고·음원 등에 필요한 권한을 확인해야 합니다. 파일을 넣었다는 이유만으로 공개 사용 권한이 생기지 않습니다.
- 참고 채널 영상, 기관 로고, 기관 원본 영상, 내부 문서와 민원 자료는 공개 예제에 포함하지 않습니다.
- 로컬 시험 영상은 자체 일러스트와 이 PC에서 생성한 한국어 합성 음성으로 만들어졌으며 실제 정책·기관을 나타내지 않습니다. 로컬 시험 파일은 `private/` 아래에 보관하고 기본 공개 목록에서 제외합니다.
- 예제 생성 스크립트는 본인의 PC에서 실행할 수 있습니다. 생성에 사용하는 시스템 음성·글꼴의 조건은 해당 시스템의 조건을 따릅니다.
