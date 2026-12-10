# ChatGPT 홈페이지 운영 기록

기록일: 2026-12-10 · 개발자 강동엽

## 1. 생각

공무원분들이 편안하게 영상을 편집하도록 소개·다운로드 홈페이지와 Windows 로컬 편집기를 연결한다. 기관 공식 서비스가 아닌 개인 개발 프로젝트다.

## 2. 계획

같은 ChatGPT Sites 프로젝트를 계속 수정해 주소를 유지한다. 홈페이지는 소개와 다운로드 안내를 제공하고, 영상·문서는 사용자의 PC 안에서 처리한다. GitHub 홈페이지 PR #1은 사용자의 병합 요청 전까지 열어 둔다.

## 3. 제작

- 공개 홈페이지: https://public-video-studio-kdy.kdy0512082.chatgpt.site
- Windows 앱 0.1.4: https://github.com/KDYPOHO/public-video-studio/releases/tag/v0.1.4
- Site ID: `appgprj_6b1a18a8a6408191b0f7a4629b45e165`
- 공개 버전: 3 / `appgver_f2bdefcb5aa48191b71e3195086b69b5`
- 홈페이지 소스 커밋: `e35e01f55c63589c351823bc4f2ae9fc79213b44`
- 배포 ID: `appgdep_6b1a22a402a08191bfdf4948530108d7`
- 작업 원본: `D:\기관 영상제작소\private\chatgpt-site`의 `dist/`
- 공개용 소스 백업: 이 저장소의 `site/`

다음 수정은 기존 Site ID와 작업 원본을 사용한다. 소스를 수정하고 PC·모바일 확인 후 동일 프로젝트에 새 버전을 저장·배포한다. 쓰기 인증은 필요할 때 갱신하며 토큰을 파일이나 저장소에 남기지 않는다. 새 Site를 만들어 주소를 바꾸지 않는다. 주소 유지와 별개로 서비스의 영구 제공을 보장하지 않는다.

## 4. 테스트 및 오류·경고 해결

- Sites 배포 상태 `succeeded`, 공개 주소의 실제 화면 확인.
- PC와 390px 모바일에서 가로 넘침 없음. PC·모바일 사진은 작업 폴더 `private/homepage-0.1.4-install-desktop.jpg`, `private/homepage-0.1.4-install-mobile.jpg`에 보관.
- 홈페이지 로컬 자산·내부 링크·중복 ID 검사 통과. Windows 다운로드 버튼이 공개된 0.1.4 앱 ZIP을 가리킴.
- 공개 ZIP을 다시 내려받아 SHA256 `88a7893bc2bf45b3d2192a1b37dbe0d08932995e52bf91f370cb62afe8d5bbef` 일치 확인.
- 최종 ZIP을 새 폴더에 풀고 Python·Node·Git 없는 PATH에서 EXE 검사 종료 코드 0 확인.
- 앱 소스 커밋 `9600c0912ea4df4e4a333ec5e8dfcbf51fee6658`의 Windows CI 성공: https://github.com/KDYPOHO/public-video-studio/actions/runs/48467590658
- 실제 합성 한국어 영상의 자동 전사·제작·가로/세로 1080p·독립 검수·검수 ZIP 확인. 자연 발화 확대 검증과 사람의 실제 음향 청취는 남아 있다.

## 5. 보고

홈페이지와 편집 화면의 디자인을 맞추고 Windows 앱 다운로드를 연결해 공개했다. Python 등을 별도로 설치하지 않고 압축을 푼 뒤 앱 아이콘으로 시작한다. 첫 실행에는 인터넷으로 AI 모델과 실행 도구를 자동 준비한다. GitHub 홈페이지 PR은 병합하지 않았다.
