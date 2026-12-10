# ChatGPT 홈페이지 운영 기록

기록일: 2026-12-10 · 개발자 강동엽

## 1. 생각

공무원분들이 편안하게 영상을 편집하도록 소개·다운로드 홈페이지와 Windows 로컬 편집기를 연결한다. 누구나 사용하는 개인 개발 프로젝트이며 기관 공식 서비스가 아니다.

## 2. 계획

같은 ChatGPT Sites 프로젝트를 계속 수정해 주소를 유지한다. 홈페이지는 소개와 다운로드 안내를 제공하고, 영상·문서는 사용자의 PC 안에서 처리한다. GitHub 홈페이지 PR #1은 사용자의 병합 요청 전까지 열어 둔다.

## 3. 제작

- 공개 홈페이지: https://public-video-studio-kdy.kdy0512082.chatgpt.site
- Windows 앱 0.1.5: https://github.com/KDYPOHO/public-video-studio/releases/tag/v0.1.5
- Site ID: `appgprj_6b1a18a8a6408191b0f7a4629b45e165`
- 공개 버전: 4 / `appgver_6db6fa0cef748191b1fa0cdbe6abf367`
- 홈페이지 소스 커밋: `d4e288f6cfe1467a271f6e1cc8615e09d8031355`
- 배포 ID: `appgdep_6b1a2c9d5abc8191b1754595728914fd`
- 작업 원본: `D:\기관 영상제작소\private\chatgpt-site`의 `dist/`
- 공개용 소스 백업: 이 저장소의 `site/`

다음 수정도 기존 Site ID와 작업 원본을 사용한다. 쓰기 인증은 필요할 때 갱신하며 토큰을 파일이나 저장소에 남기지 않는다. 새 Site를 만들어 주소를 바꾸지 않는다. 주소 유지와 별개로 서비스의 영구 제공을 보장하지 않는다.

## 4. 테스트 및 오류·경고 해결

- Sites 배포 상태 `succeeded`, 공개 주소의 실제 최신 다운로드와 CPU 안내 확인.
- PC 기본 화면과 390px 모바일에서 가로 넘침 없음. 화면 사진은 `private/homepage-0.1.5-install-desktop.png`, `private/homepage-0.1.5-install-mobile.png`에 보관.
- 홈페이지 로컬 자산·내부 링크·중복 ID 검사 통과. 모든 Release 링크는 0.1.5이며 직접 ZIP 다운로드도 같은 버전을 가리킨다.
- 공개 ZIP HTTP 200 / 59,836,646바이트. 업로드 자산을 다시 받아 SHA256 `55d8872a7120d0272beb0dc3620e2afeb473dd85ca2587bfe73f848566002ea5` 일치 확인.
- 앱 소스 `9862d58279c1d62336538d84b5db6897333399bb`의 [Windows CI 성공](https://github.com/KDYPOHO/public-video-studio/actions/runs/48471967203). 로컬 회귀 169개·Ruff·TypeScript/Vite 통과.
- [최종 ZIP 실제 CPU 시험](0.1.5검증.md): 영상 한 편에서 전사·제작·가로/세로 1080p·AI 독립 검수·검수 ZIP 확인. 33.77초 영상은 533.58초에 완료했다. 원본 보존·미확인 상태 배포 차단도 통과했다.
- Microsoft 공식 패키지에서 실행 DLL을 자동 준비하고 실제 whisper·llama가 앱 내부 DLL을 로딩했다. CUDA 도구의 시작·RTX 4060 인식도 확인했다.

## 5. 보고

0.1.5 Windows 시험판과 홈페이지 갱신을 완료했다. 압축을 풀고 앱 아이콘으로 시작하며 첫 실행에 인터넷으로 모델·도구를 자동 준비한다. 자연 발화 현장 확대 시험과 사람의 실제 음향 청취가 남아 있다는 안내를 유지한다. GitHub 홈페이지 PR은 병합하지 않았다.
