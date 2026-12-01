# site/ — GitHub Pages 공개 영역

`main` 에 push 하면 Actions 가 이 폴더를 배포합니다. 주소: `https://mkim0628.github.io/paper-lab/`

## 앱 추가 (Gemini Canvas 결과물)
1. `site/apps/<슬러그>/index.html` 로 저장 (슬러그: 영문 소문자·숫자·`-`, 예: `flashattention-explorer`)
   - Canvas 코드가 **단일 HTML**이어야 합니다. 외부 라이브러리는 CDN `<script>` 로 불러오세요.
   - 리소스는 **상대경로**(`./img.png`) 로만 참조하세요 (`/img.png` 는 깨짐).
2. (선택) 같은 폴더에 `meta.json` (`site/apps/_example/` 참고) — 논문 제목/arXiv/설명이 갤러리에 표시됨.
3. 커밋·push → 배포 후 `https://mkim0628.github.io/paper-lab/apps/<슬러그>/`

갤러리(`site/index.html`)는 배포 시 자동 생성되므로 직접 수정하지 마세요. 로컬 확인: `python3 scripts/build_site.py && python3 -m http.server -d site`
