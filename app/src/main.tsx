import React, { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowRight,
  Check,
  ChevronRight,
  CircleAlert,
  Clock3,
  Download,
  FileCheck2,
  FileText,
  Film,
  FolderOpen,
  Image,
  LoaderCircle,
  LockKeyhole,
  MonitorPlay,
  Plus,
  RefreshCw,
  ShieldCheck,
  Smartphone,
  Sparkles,
  Square,
  Upload,
  X,
} from "lucide-react";
import "./style.css";

type Cue = { start: number; end: number; text: string };
type Issue = {
  code: string;
  message: string;
  time: number;
  severity: string;
  evidence: string;
};
type Asset = {
  id: string;
  name: string;
  kind: string;
  size: number;
  source: string;
  rights: boolean;
  official: boolean;
};
type Summary = { id: string; title: string; status: string; updated: string };
type Project = Summary & {
  stage: string;
  assets: Asset[];
  events: { time: string; message: string; detail: string }[];
  settings: { trim_silence: boolean; music: boolean };
  source_cues?: Cue[];
  caption_override?: Cue[];
  error?: string;
  exclusions: { start: number; end: number }[];
  preserved_ranges?: { start: number; end: number }[];
  review?: {
    issues: Issue[];
    ai_reviewed: boolean;
    release_allowed: boolean;
    limitations: string[];
    ai_summaries?: string[];
  };
  render_fingerprint?: string;
  playback_confirmed?: boolean;
  metadata?: { title: string; description: string; tags: string[] };
  plan?: { cues: Cue[]; duration: number };
};
type Health = {
  version: string;
  models: { asr: { ready: boolean }; llm: { ready: boolean } };
  font_ready: boolean;
  support: string;
};
let token = "";
async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = {
    "X-Studio-Token": token,
    ...(init.headers as Record<string, string>),
  };
  if (init.body && !(init.body instanceof FormData))
    headers["Content-Type"] = "application/json";
  const response = await fetch("/api" + path, { ...init, headers });
  if (!response.ok) {
    const data = await response
      .json()
      .catch(() => ({ detail: "서버 연결을 확인하세요." }));
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : "입력 내용과 파일을 확인하세요.",
    );
  }
  return response.json();
}
const active = (p: Project | null) =>
  !!p && ["running", "queued", "cancelling"].includes(p.status);
const clock = (n: number) =>
  `${Math.floor(n / 60)
    .toString()
    .padStart(2, "0")}:${Math.floor(n % 60)
    .toString()
    .padStart(2, "0")}`;
const statusLabel: Record<string, string> = {
  draft: "입력 준비",
  queued: "실행 대기",
  running: "제작 중",
  cancelling: "취소 중",
  cancelled: "취소됨",
  interrupted: "중단됨",
  error: "확인 필요",
  reviewed: "검수본 완료",
};
const kindLabel: Record<string, string> = {
  video: "원본 영상",
  document: "공식 자료",
  photo: "사진",
  subtitle: "자막",
  music: "음원",
};

function App() {
  const [health, setHealth] = useState<Health | null>(null),
    [projects, setProjects] = useState<Summary[]>([]),
    [project, setProject] = useState<Project | null>(null);
  const [step, setStep] = useState(1),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [title, setTitle] = useState(""),
    [source, setSource] = useState(""),
    [rights, setRights] = useState(false),
    [official, setOfficial] = useState(false);
  const [files, setFiles] = useState<File[]>([]),
    [uploadPct, setUploadPct] = useState<number | null>(null),
    [orientation, setOrientation] = useState("landscape");
  const [editCues, setEditCues] = useState<Cue[]>([]),
    [editing, setEditing] = useState(false),
    [playback, setPlayback] = useState({ landscape: false, portrait: false }),
    [exclusion, setExclusion] = useState({ start: 0, end: 0 }),
    [preservation, setPreservation] = useState({ start: 0, end: 0 });
  const video = useRef<HTMLVideoElement>(null),
    input = useRef<HTMLInputElement>(null),
    xhr = useRef<XMLHttpRequest | null>(null);
  const refreshList = useCallback(
    async () => setProjects(await api<Summary[]>("/projects")),
    [],
  );
  useEffect(() => {
    (async () => {
      try {
        token = (await api<{ token: string }>("/session")).token;
        setHealth(await api<Health>("/status"));
        await refreshList();
      } catch (e) {
        setError(String(e));
      }
    })();
  }, [refreshList]);
  useEffect(() => {
    if (!project || !active(project)) return;
    const id = project.id;
    const timer = setInterval(async () => {
      try {
        const p = await api<Project>("/projects/" + id);
        setProject(p);
        if (p.status === "reviewed") {
          setStep(3);
          setPlayback({ landscape: false, portrait: false });
          await refreshList();
        }
        if (!active(p)) await refreshList();
      } catch (e) {
        setError(String(e));
      }
    }, 1500);
    return () => clearInterval(timer);
  }, [project?.id, project?.status, refreshList]);
  async function task(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  async function select(id: string) {
    await task(async () => {
      const p = await api<Project>("/projects/" + id);
      setProject(p);
      setStep(p.status === "reviewed" ? 3 : active(p) ? 2 : 1);
      setEditing(false);
      setPlayback({ landscape: false, portrait: false });
    });
  }
  async function create() {
    const p = await api<Project>("/projects", {
      method: "POST",
      body: JSON.stringify({ title: title.trim() || "새 안내 영상" }),
    });
    setProject(p);
    setStep(1);
    setFiles([]);
    setEditing(false);
    setTitle("");
    await refreshList();
    return p;
  }
  async function upload() {
    await task(async () => {
      const startsVideo = files.some((file) => /\.(mp4|mov)$/i.test(file.name));
      const p = project || (await create());
      const form = new FormData();
      files.forEach((f) => form.append("files", f));
      form.append("source", source);
      form.append("rights", String(rights));
      form.append("official", String(official));
      setUploadPct(0);
      try {
        const result = await new Promise<Project>((resolve, reject) => {
          const req = new XMLHttpRequest();
          xhr.current = req;
          req.open("POST", `/api/projects/${p.id}/assets`);
          req.setRequestHeader("X-Studio-Token", token);
          req.upload.onprogress = (e) =>
            e.lengthComputable &&
            setUploadPct(Math.round((100 * e.loaded) / e.total));
          req.onload = () => {
            const data = JSON.parse(req.responseText);
            req.status < 300
              ? resolve(data)
              : reject(new Error(data.detail || "업로드 실패"));
          };
          req.onerror = () => reject(new Error("업로드 연결이 끊겼습니다."));
          req.onabort = () => reject(new Error("업로드를 취소했습니다."));
          req.send(form);
        });
        setProject(result);
        setFiles([]);
        if (input.current) input.current.value = "";
        if (startsVideo) {
          setProject(
            await api<Project>(`/projects/${p.id}/run`, { method: "POST" }),
          );
          setStep(2);
          setEditing(false);
        }
        await refreshList();
      } finally {
        setUploadPct(null);
        xhr.current = null;
      }
    });
  }
  async function run() {
    if (!project) return;
    await task(async () => {
      setProject(
        await api<Project>(`/projects/${project.id}/run`, { method: "POST" }),
      );
      setStep(2);
      setEditing(false);
      await refreshList();
    });
  }
  async function updateAsset(a: Asset) {
    if (!project) return;
    await task(async () => {
      setProject(
        await api<Project>(`/projects/${project.id}/assets/${a.id}`, {
          method: "PATCH",
          body: JSON.stringify({
            source: a.source,
            rights: a.rights,
            official: a.official,
          }),
        }),
      );
    });
  }
  function seek(time: number) {
    if (video.current) {
      video.current.currentTime = time;
      video.current.focus();
    }
  }
  const blocking =
    project?.review?.issues.filter((i) => i.severity === "blocker") || [];
  const warnings =
    project?.review?.issues.filter((i) => i.severity !== "blocker") || [];
  const assetUrl = (name: string) =>
    `/api/projects/${project?.id}/files/${name}?v=${project?.render_fingerprint || "current"}`;
  const preservationControls = project &&
    project.assets.some((a) => a.kind === "video") && (
      <div className="preservation-controls">
        <h3>의도한 쉼·장면 보존</h3>
        <p className="small-note">
          원본 영상에서 확인한 시작·끝 초를 입력하세요. 위 검수 플레이어는
          편집된 출력 시간이므로 이 칸에 옮기면 안 됩니다. 보존 구간과 겹치는
          자동 무음·반복 삭제를 멈추고, 명시적 제외와 충돌하면 알려 드립니다.
        </p>
        <div className="exclude-form">
          <label>
            원본 시작 초
            <input
              aria-label="보존 원본 시작 초"
              type="number"
              min="0"
              max="600"
              step="0.1"
              value={preservation.start}
              onChange={(e) =>
                setPreservation({
                  ...preservation,
                  start: Number(e.target.value),
                })
              }
            />
          </label>
          <label>
            원본 끝 초
            <input
              aria-label="보존 원본 끝 초"
              type="number"
              min="0"
              max="600"
              step="0.1"
              value={preservation.end}
              onChange={(e) =>
                setPreservation({
                  ...preservation,
                  end: Number(e.target.value),
                })
              }
            />
          </label>
          <button
            className="secondary"
            disabled={
              busy || active(project) || preservation.end <= preservation.start
            }
            onClick={() =>
              task(async () => {
                setProject(
                  await api<Project>(`/projects/${project.id}/preserve`, {
                    method: "POST",
                    body: JSON.stringify(preservation),
                  }),
                );
                setStep(1);
              })
            }
          >
            보존 구간 추가
          </button>
        </div>
        {!!project.preserved_ranges?.length && (
          <div className="small-note">
            보존 요청:{" "}
            {project.preserved_ranges
              .map((x) => `${x.start}~${x.end}초`)
              .join(", ")}{" "}
            · 저장 후 다시 제작하세요.
            <button
              className="text-button"
              disabled={busy || active(project)}
              onClick={() =>
                task(async () => {
                  setProject(
                    await api<Project>(`/projects/${project.id}/preserve`, {
                      method: "DELETE",
                    }),
                  );
                  setStep(1);
                })
              }
            >
              보존 초기화
            </button>
          </div>
        )}
      </div>
    );
  return (
    <div className="shell">
      <aside className="sidebar">
        <a className="brand" href="/" aria-label="공공영상 제작소 홈">
          <span className="brand-seal" aria-hidden="true">
            영상
          </span>
          <span className="brand-name">
            공공영상
            <br />
            제작소
          </span>
        </a>
        <div className="workspace-label">
          개인 작업 공간 <span>LOCAL</span>
        </div>
        <button
          className="new-project"
          onClick={() => {
            setProject(null);
            setFiles([]);
            setStep(1);
            setEditing(false);
            setError("");
          }}
        >
          <Plus size={18} /> 새 영상 만들기
        </button>
        <div className="nav-label">
          내 프로젝트 <span>{projects.length}</span>
        </div>
        <nav className="projects">
          {projects.map((p) => (
            <button
              key={p.id}
              className={
                "project-link " + (project?.id === p.id ? "selected" : "")
              }
              onClick={() => select(p.id)}
            >
              <FolderOpen size={17} />
              <span>
                <b>{p.title}</b>
                <small>{statusLabel[p.status] || p.status}</small>
              </span>
              {p.status === "running" && <span className="live-dot" />}
            </button>
          ))}
          {!projects.length && (
            <p className="empty-library">
              첫 영상을 만들어 보세요.
              <br />
              작업은 이 PC에 저장됩니다.
            </p>
          )}
        </nav>
        <div className="local-card">
          <LockKeyhole size={19} />
          <strong>자료는 이 PC 안에</strong>
          <p>
            원본 보존 · 로컬 AI 처리
            <br />
            외부 전송 없이 제작합니다.
          </p>
        </div>
        <div className="sidebar-footer">
          누구나 쓰는 도구, 공공업무부터.
          <br />
          개인 개발자 강동엽
          <br />
          <span>기관 공식 서비스가 아닙니다.</span>
        </div>
      </aside>
      <main>
        <header className="topbar">
          <div>
            <span className="breadcrumb">작업 공간</span>
            <ChevronRight size={14} />
            <b>{project?.title || "새 영상 만들기"}</b>
          </div>
          <span className="local-badge">
            <span />이 PC에서 실행 중
          </span>
        </header>
        <div className="mobile-projects">
          <label>
            <FolderOpen size={16} />
            <select
              aria-label="프로젝트 선택"
              value={project?.id || ""}
              onChange={(event) =>
                event.target.value && select(event.target.value)
              }
            >
              <option value="">프로젝트 선택</option>
              {projects.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.title} · {statusLabel[item.status] || item.status}
                </option>
              ))}
            </select>
          </label>
          <button
            className="secondary compact"
            onClick={() => {
              setProject(null);
              setFiles([]);
              setStep(1);
              setEditing(false);
              setError("");
            }}
          >
            <Plus size={14} /> 새 영상
          </button>
        </div>
        <div className="content">
          <div className="page-heading studio-banner">
            <div>
              <div className="eyebrow">우리의 소식을, 더 편안하게</div>
              <div className="banner-brand" aria-label="공공영상 제작소">
                <span>공공영상 제작소</span>
                <span className="brand-seal" aria-hidden="true">
                  영상
                </span>
              </div>
              <h1 className="banner-heading">
                {step === 1
                  ? "영상 한 편으로 시작하세요."
                  : step === 2
                    ? "원문을 지키며 만들고 있습니다."
                    : "게시 전, 한 번 더 확인하세요."}
              </h1>
              <p>
                {step === 1
                  ? "편집이 낯선 공무원분들도 편안하게. 자막부터 검수본까지 함께 준비합니다."
                  : step === 2
                    ? "한국어 자막, 가로·세로 편집, 독립 검수를 이 PC에서 진행합니다."
                    : "날짜와 조건, 자막과 소리를 살펴보고 게시 준비물을 내려받으세요."}
              </p>
            </div>
            <div className="edition">
              LOCAL EDITION
              <span>
                v{health?.version.split(".").slice(0, 2).join(".") || "0.1"}
              </span>
            </div>
            <span className="landscape-credit">AI 가상 풍경</span>
          </div>
          <nav className="steps" aria-label="제작 단계">
            {[
              {
                n: 1,
                title: "영상 넣기",
                sub: "영상 한 편이면 시작",
                icon: Upload,
              },
              {
                n: 2,
                title: "AI 자동 편집",
                sub: "자막 · 편집 · 검수",
                icon: Sparkles,
              },
              {
                n: 3,
                title: "검수본 확인",
                sub: "확인 · 수정 · 내보내기",
                icon: FileCheck2,
              },
            ].map(({ n, title: label, sub, icon: Icon }) => (
              <button
                key={n}
                className={step === n ? "current" : ""}
                aria-current={step === n ? "step" : undefined}
                onClick={() => setStep(n)}
                disabled={n > 1 && !project}
              >
                <span className="step-number">{n}</span>
                <span>
                  <b>{label}</b>
                  <small>{sub}</small>
                </span>
                <Icon size={22} />
              </button>
            ))}
          </nav>
          {error && (
            <div className="alert error" role="alert">
              <CircleAlert size={19} />
              <span>{error}</span>
              <button aria-label="오류 닫기" onClick={() => setError("")}>
                <X size={18} />
              </button>
            </div>
          )}
          {health &&
            (!health.models.asr.ready ||
              !health.models.llm.ready ||
              !health.font_ready) && (
              <div className="alert warning">
                <CircleAlert size={19} />
                <span>
                  <b>로컬 제작 환경을 준비해 주세요.</b>{" "}
                  {!health.models.asr.ready ? "음성 모델 " : ""}
                  {!health.models.llm.ready ? "제작·검수 모델 " : ""}
                  {!health.font_ready ? "한글 글꼴 " : ""}설치가 필요합니다.{" "}
                  <code>docs/설치및사용.md</code> 참고 · SRT를 넣으면 AI 미검수
                  상태의 검수본 제작이 가능합니다.
                </span>
              </div>
            )}
          {step === 1 && (
            <div className="input-grid">
              <section className="panel input-panel">
                <div className="panel-title">
                  <span className="section-index">01</span>
                  <div>
                    <h2>어떤 소식을 전할까요?</h2>
                    <p>영상을 선택하고 자동 제작을 눌러 주세요.</p>
                  </div>
                </div>
                <div
                  className={"drop-zone " + (files.length ? "has-files" : "")}
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={(e) => {
                    e.preventDefault();
                    if (!active(project))
                      setFiles(Array.from(e.dataTransfer.files));
                  }}
                >
                  <div className="upload-icon">
                    <Upload size={27} />
                  </div>
                  <h3>
                    {files.length
                      ? `${files.length}개 파일을 선택했습니다`
                      : "영상 한 편을 이곳에 놓으세요"}
                  </h3>
                  <p>
                    영상 한 편이면 시작할 수 있어요. 문서·사진·자막은
                    선택입니다.
                  </p>
                  <button
                    className="secondary choose-video"
                    disabled={busy || active(project)}
                    onClick={() => input.current?.click()}
                  >
                    <Film size={20} />{" "}
                    {files.length ? "파일 다시 선택" : "영상 선택"}
                  </button>
                  <input
                    ref={input}
                    type="file"
                    multiple
                    accept=".mp4,.mov,.txt,.pdf,.docx,.hwpx,.jpg,.jpeg,.png,.srt,.wav,.mp3,.m4a,.aac"
                    hidden
                    onChange={(e) => setFiles(Array.from(e.target.files || []))}
                  />
                  <small>영상 한 편 · 최대 10분 / 2GB · MP4, MOV</small>
                </div>
                {files.length > 0 && (
                  <div className="chosen-files">
                    {files.map((f, i) => (
                      <div key={i}>
                        <FileText size={15} />
                        <span>{f.name}</span>
                        <small>{(f.size / 1024 / 1024).toFixed(1)} MB</small>
                      </div>
                    ))}
                  </div>
                )}
                <details className="optional-details">
                  <summary>
                    <span>
                      <FileText size={18} /> 선택 자료·출처·권한
                    </span>
                    <span className="summary-hint">필요할 때만 펼치세요</span>
                  </summary>
                  <div className="details-body">
                    <p className="small-note">
                      문서·사진·자막·음원은 파일 선택에서 영상과 함께 고를 수
                      있습니다. 모두 선택 사항입니다.
                    </p>
                    {!project && (
                      <label className="field">
                        프로젝트 이름 (선택)
                        <input
                          value={title}
                          onChange={(e) => setTitle(e.target.value)}
                          placeholder="예: 주민 문화교실 참여 안내"
                          maxLength={120}
                        />
                      </label>
                    )}
                    <div className="file-types">
                      <span>
                        <Film size={17} />
                        <b>영상</b> MP4 · MOV
                      </span>
                      <span>
                        <FileText size={17} />
                        <b>문서</b> TXT · PDF · DOCX · HWPX
                      </span>
                      <span>
                        <Image size={17} />
                        <b>사진</b> JPG · PNG
                      </span>
                    </div>
                    <label className="field">
                      이번 자료의 출처 (선택)
                      <input
                        value={source}
                        onChange={(e) => setSource(e.target.value)}
                        placeholder="예: 직접 촬영 / ○○기관 2026년 참여 안내문"
                        maxLength={1000}
                      />
                    </label>
                    <div className="check-stack">
                      <label>
                        <input
                          type="checkbox"
                          checked={rights}
                          onChange={(e) => setRights(e.target.checked)}
                        />
                        이번에 넣는 자료의 영상 제작·게시 사용 권한을
                        확인했습니다.
                      </label>
                      <label>
                        <input
                          type="checkbox"
                          checked={official}
                          onChange={(e) => setOfficial(e.target.checked)}
                        />
                        포함된 문서는 발행기관과 내용을 확인한 공식 근거입니다.
                      </label>
                    </div>
                    <p className="small-note">
                      스캔 PDF·HWP는 텍스트가 있는 PDF·TXT·DOCX·HWPX로 바꿔 넣어
                      주세요.
                    </p>
                  </div>
                </details>
                <div className="upload-action">
                  <span>
                    출처·권한 체크 없이도 제작할 수 있어요. 배포 전에 실제로
                    확인해 주세요.
                  </span>
                  <button
                    className="primary make-video"
                    disabled={!files.length || busy || active(project)}
                    onClick={upload}
                  >
                    {busy ? (
                      <LoaderCircle className="spin" size={17} />
                    ) : (
                      <Upload size={17} />
                    )}{" "}
                    {uploadPct !== null
                      ? `업로드 ${uploadPct}%`
                      : !files.length ||
                          files.some((f) => /\.(mp4|mov)$/i.test(f.name))
                        ? "영상 올리고 자동 제작"
                        : "자료 저장"}
                  </button>
                  {uploadPct !== null && (
                    <button
                      className="text-button"
                      onClick={() => xhr.current?.abort()}
                    >
                      취소
                    </button>
                  )}
                </div>
              </section>
              <aside className="input-aside">
                <section className="panel output-preview">
                  <div className="mini-label">이렇게 준비해 드려요</div>
                  <div className="format-preview">
                    <div className="preview-wide">
                      <span>16:9</span>
                      <div />
                      <small>강동엽</small>
                    </div>
                    <div className="preview-tall">
                      <span>9:16</span>
                      <div />
                      <small>강동엽</small>
                    </div>
                  </div>
                  <h3>하나의 원본, 두 가지 화면</h3>
                  <p>
                    가로 1920×1080
                    <br />
                    세로 1080×1920
                  </p>
                  <ul>
                    <li>
                      <Check size={16} />
                      원래 목소리와 중요한 조건 보존
                    </li>
                    <li>
                      <Check size={16} />
                      읽기 쉬운 한국어 자막과 SRT
                    </li>
                    <li>
                      <Check size={16} />
                      표지·게시 문구·출처·검수 보고
                    </li>
                  </ul>
                </section>
                <section className="notice">
                  <ShieldCheck size={21} />
                  <h3>빠르게 만들고, 신중하게 게시합니다.</h3>
                  <p>
                    날짜·금액·대상·예외와 사용 권한이 확인되지 않으면 배포를
                    멈춥니다. 검수용 묶음은 먼저 받을 수 있습니다.
                  </p>
                </section>
              </aside>
              {project && (
                <section className="panel assets-panel">
                  <div className="panel-title">
                    <div>
                      <h2>
                        저장된 자료{" "}
                        <span className="count">{project.assets.length}</span>
                      </h2>
                      <p>
                        개별 자료의 출처와 권한을 확인하세요. 입력 제거 시에도
                        원본 파일은 보관합니다.
                      </p>
                    </div>
                  </div>
                  {project.assets.map((a) => (
                    <AssetRow
                      key={a.id}
                      asset={a}
                      disabled={busy || active(project)}
                      save={updateAsset}
                      remove={() =>
                        task(async () =>
                          setProject(
                            await api<Project>(
                              `/projects/${project.id}/assets/${a.id}`,
                              { method: "DELETE" },
                            ),
                          ),
                        )
                      }
                    />
                  ))}
                  {!project.assets.length && (
                    <p className="muted">자료 저장 후 여기에 표시됩니다.</p>
                  )}
                  <details className="optional-details advanced-settings">
                    <summary>
                      <span>
                        <Sparkles size={18} /> 고급 편집 설정
                      </span>
                      <span className="summary-hint">
                        무음·배경음·장면 보존
                      </span>
                    </summary>
                    <div className="details-body">
                      <div className="settings">
                        <label>
                          <input
                            type="checkbox"
                            checked={project.settings.trim_silence}
                            disabled={busy || active(project)}
                            onChange={(e) =>
                              task(async () =>
                                setProject(
                                  await api<Project>(
                                    `/projects/${project.id}/settings`,
                                    {
                                      method: "PUT",
                                      body: JSON.stringify({
                                        ...project.settings,
                                        trim_silence: e.target.checked,
                                      }),
                                    },
                                  ),
                                ),
                              )
                            }
                          />
                          발화와 겹치지 않는 긴 무음만 줄이기
                        </label>
                        <label>
                          <input
                            type="checkbox"
                            checked={project.settings.music}
                            disabled={busy || active(project)}
                            onChange={(e) =>
                              task(async () =>
                                setProject(
                                  await api<Project>(
                                    `/projects/${project.id}/settings`,
                                    {
                                      method: "PUT",
                                      body: JSON.stringify({
                                        ...project.settings,
                                        music: e.target.checked,
                                      }),
                                    },
                                  ),
                                ),
                              )
                            }
                          />
                          승인한 음원을 작은 배경음으로 사용
                        </label>
                      </div>
                      {preservationControls}
                    </div>
                  </details>
                  <div className="bottom-action">
                    <p>자막 수정과 증빙 보완은 검수 후에도 가능합니다.</p>
                    <button
                      className="primary"
                      disabled={
                        busy ||
                        active(project) ||
                        !project.assets.some((a) => a.kind === "video")
                      }
                      onClick={run}
                    >
                      <Sparkles size={18} /> AI 자동 편집 시작{" "}
                      <ArrowRight size={17} />
                    </button>
                  </div>
                </section>
              )}
            </div>
          )}
          {step === 2 && project && (
            <div className="process-grid">
              <section className="panel process-main" aria-live="polite">
                <div
                  className={
                    "process-orb " + (active(project) ? "working" : "")
                  }
                >
                  <Sparkles size={35} />
                </div>
                <div className="mini-label">{statusLabel[project.status]}</div>
                <h2>{project.stage}</h2>
                <p className="muted">
                  실행 기록은 실제로 완료한 단계와 처리 도구의 상태를 보여
                  줍니다.
                </p>
                <div className="process-phases">
                  {[
                    "원본·자료 확인",
                    "한국어 자막",
                    "제작 판단·편집",
                    "가로·세로 렌더",
                    "독립 검수",
                  ].map((x, i) => (
                    <span key={x}>
                      <b>{i + 1}</b>
                      {x}
                    </span>
                  ))}
                </div>
                {project.error && (
                  <div className="alert error">{project.error}</div>
                )}
                <div className="process-actions">
                  {active(project) ? (
                    <button
                      className="secondary danger"
                      disabled={project.status === "cancelling"}
                      onClick={() =>
                        task(async () =>
                          setProject(
                            await api<Project>(
                              `/projects/${project.id}/cancel`,
                              { method: "POST" },
                            ),
                          ),
                        )
                      }
                    >
                      <Square size={15} />
                      작업 취소
                    </button>
                  ) : (
                    <>
                      <button className="secondary" onClick={() => setStep(1)}>
                        입력 확인
                      </button>
                      <button
                        className="primary"
                        onClick={
                          project.status === "reviewed" ? () => setStep(3) : run
                        }
                      >
                        {project.status === "reviewed"
                          ? "검수본 보기"
                          : "다시 실행"}
                        <ArrowRight size={17} />
                      </button>
                    </>
                  )}
                </div>
                <div className="small-note">
                  취소하면 실행 중인 도구를 종료합니다. 원본과 성공한 단계는
                  보존하며 다시 실행할 때 활용합니다.
                </div>
              </section>
              <section className="panel log-panel">
                <h3>
                  <Clock3 size={18} /> 실행 기록
                </h3>
                {!project.events.length && (
                  <p className="muted">
                    편집 시작을 누르면 실제 처리 기록이 표시됩니다.
                  </p>
                )}
                <div className="event-list">
                  {[...project.events].reverse().map((e, i) => (
                    <div key={i}>
                      <span className="event-dot" />
                      <small>
                        {new Date(e.time).toLocaleTimeString("ko-KR")}
                      </small>
                      <b>{e.message}</b>
                      {e.detail && (
                        <details>
                          <summary>자세히</summary>
                          <pre>{e.detail}</pre>
                        </details>
                      )}
                    </div>
                  ))}
                </div>
              </section>
            </div>
          )}
          {step === 3 &&
            project &&
            (!project.review ? (
              <section className="panel empty-state">
                <MonitorPlay size={38} />
                <h2>검수본을 아직 준비 중입니다.</h2>
                <p>입력을 확인하고 자동 편집을 실행해 주세요.</p>
                <button
                  className="primary"
                  onClick={() => setStep(active(project) ? 2 : 1)}
                >
                  작업 화면으로
                  <ArrowRight size={17} />
                </button>
              </section>
            ) : (
              <>
                <div className="review-top">
                  <div className="review-state">
                    <span
                      className={
                        "state-icon " + (blocking.length ? "needs-review" : "")
                      }
                    >
                      <FileCheck2 size={23} />
                    </span>
                    <div>
                      <h2>
                        {blocking.length
                          ? `게시 전 확인 ${blocking.length}건`
                          : "배포 준비 완료"}
                      </h2>
                      <p>
                        {project.review.ai_reviewed
                          ? "독립 AI 검수 완료"
                          : "독립 AI 검수 미완료"}{" "}
                        · 품질 주의 {warnings.length}건
                      </p>
                    </div>
                  </div>
                  <button className="secondary" disabled={busy} onClick={run}>
                    <RefreshCw size={16} />
                    다시 제작·검수
                  </button>
                </div>
                <div className="review-grid">
                  <section className="panel player-panel">
                    <div className="player-tabs">
                      <button
                        className={
                          orientation === "landscape" ? "selected" : ""
                        }
                        onClick={() => setOrientation("landscape")}
                      >
                        <MonitorPlay size={17} />
                        가로 16:9
                      </button>
                      <button
                        className={orientation === "portrait" ? "selected" : ""}
                        onClick={() => setOrientation("portrait")}
                      >
                        <Smartphone size={17} />
                        세로 9:16
                      </button>
                      <span>1080p · H.264</span>
                    </div>
                    <div className={"video-stage " + orientation}>
                      <video
                        ref={video}
                        key={assetUrl(orientation + ".mp4")}
                        src={assetUrl(orientation + ".mp4")}
                        controls
                        preload="metadata"
                      />
                    </div>
                    <div className="player-caption">
                      <span>
                        <LockKeyhole size={14} />
                        원본 비율 보존
                      </span>
                      <a href={assetUrl(orientation + ".srt")} download>
                        <Download size={14} />
                        SRT 자막
                      </a>
                    </div>
                    <div className="playback-confirm">
                      <b>실제 재생 확인</b>
                      <p>
                        두 영상을 끝까지 보고 소리·자막·화면 속 글자·개인정보를
                        확인하세요.
                      </p>
                      <div>
                        <label>
                          <input
                            type="checkbox"
                            checked={
                              playback.landscape || !!project.playback_confirmed
                            }
                            disabled={!!project.playback_confirmed}
                            onChange={(e) =>
                              setPlayback({
                                ...playback,
                                landscape: e.target.checked,
                              })
                            }
                          />
                          가로 영상·음향
                        </label>
                        <label>
                          <input
                            type="checkbox"
                            checked={
                              playback.portrait || !!project.playback_confirmed
                            }
                            disabled={!!project.playback_confirmed}
                            onChange={(e) =>
                              setPlayback({
                                ...playback,
                                portrait: e.target.checked,
                              })
                            }
                          />
                          세로 영상·음향
                        </label>
                      </div>
                      <button
                        className="secondary"
                        disabled={
                          busy ||
                          !!project.playback_confirmed ||
                          !playback.landscape ||
                          !playback.portrait
                        }
                        onClick={() =>
                          task(async () =>
                            setProject(
                              await api<Project>(
                                `/projects/${project.id}/playback`,
                                {
                                  method: "POST",
                                  body: JSON.stringify({
                                    ...playback,
                                    fingerprint: project.render_fingerprint,
                                  }),
                                },
                              ),
                            ),
                          )
                        }
                      >
                        {project.playback_confirmed ? (
                          <Check size={15} />
                        ) : null}
                        {project.playback_confirmed
                          ? "재생 확인 완료"
                          : "재생 확인 저장"}
                      </button>
                    </div>
                  </section>
                  <section className="panel issues-panel">
                    <h3>
                      검수 메모{" "}
                      <span className="count">
                        {project.review.issues.length}
                      </span>
                    </h3>
                    <p className="muted">
                      시간을 누르면 해당 장면으로 이동합니다.
                    </p>
                    <div className="issue-list">
                      {project.review.issues.map((i, n) => (
                        <article className={"issue " + i.severity} key={n}>
                          <div>
                            <span>
                              {i.severity === "blocker"
                                ? "확인 필요"
                                : "품질 주의"}
                            </span>
                            <button onClick={() => seek(i.time)}>
                              {clock(i.time)}
                              <ChevronRight size={13} />
                            </button>
                          </div>
                          <p>{i.message}</p>
                          {i.evidence && <small>{i.evidence}</small>}
                        </article>
                      ))}
                      {!project.review.issues.length && (
                        <div className="passed">
                          <ShieldCheck size={28} />
                          <p>자동 검수와 재생 확인을 통과했습니다.</p>
                        </div>
                      )}
                    </div>
                    <div className="issue-help">
                      사실·권한 문제는 확인 체크로 해제되지 않습니다. 자막 수정,
                      공식 증빙 추가, 문제 구간 제외 후 다시 검수하세요.
                    </div>
                  </section>
                </div>
                <section className="panel correction-panel">
                  <div className="panel-title">
                    <div>
                      <h2>내용 보완</h2>
                      <p>
                        원문 의미를 확인하며 수정하세요. 저장 후 다시
                        제작·검수가 필요합니다.
                      </p>
                    </div>
                    <button
                      className="secondary"
                      onClick={() => {
                        setEditing(!editing);
                        setEditCues(
                          (
                            project.caption_override ||
                            project.source_cues ||
                            []
                          ).map((c) => ({ ...c })),
                        );
                      }}
                    >
                      {editing ? "자막 접기" : "자막 수정"}
                    </button>
                  </div>
                  {editing && (
                    <div className="caption-editor">
                      <p className="small-note">
                        아래 시간은 원본 기준입니다. 숫자·조건을 바꿀 때는 공식
                        증빙을 함께 확인하세요.
                      </p>
                      {editCues.map((c, i) => (
                        <div key={i}>
                          <span>{i + 1}</span>
                          <input
                            aria-label={`${i + 1}번 시작 초`}
                            type="number"
                            min="0"
                            step=".01"
                            value={c.start}
                            onChange={(e) =>
                              setEditCues(
                                editCues.map((x, n) =>
                                  n === i
                                    ? { ...x, start: Number(e.target.value) }
                                    : x,
                                ),
                              )
                            }
                          />
                          <input
                            aria-label={`${i + 1}번 끝 초`}
                            type="number"
                            min="0"
                            step=".01"
                            value={c.end}
                            onChange={(e) =>
                              setEditCues(
                                editCues.map((x, n) =>
                                  n === i
                                    ? { ...x, end: Number(e.target.value) }
                                    : x,
                                ),
                              )
                            }
                          />
                          <textarea
                            aria-label={`${i + 1}번 자막`}
                            value={c.text}
                            rows={2}
                            onChange={(e) =>
                              setEditCues(
                                editCues.map((x, n) =>
                                  n === i ? { ...x, text: e.target.value } : x,
                                ),
                              )
                            }
                          />
                        </div>
                      ))}
                      <button
                        className="primary"
                        disabled={busy}
                        onClick={() =>
                          task(async () => {
                            await api(`/projects/${project.id}/subtitles`, {
                              method: "PUT",
                              body: JSON.stringify({
                                cues: editCues.map(({ start, end, text }) => ({
                                  start,
                                  end,
                                  text,
                                })),
                              }),
                            });
                            setProject(
                              await api<Project>(
                                `/projects/${project.id}/run`,
                                { method: "POST" },
                              ),
                            );
                            setStep(2);
                            setEditing(false);
                          })
                        }
                      >
                        수정 자막으로 다시 제작
                        <RefreshCw size={16} />
                      </button>
                    </div>
                  )}
                  {preservationControls}
                  <div className="correction-actions">
                    <button className="secondary" onClick={() => setStep(1)}>
                      <Plus size={16} />
                      공식 증빙·권한 보완
                    </button>
                    <div className="exclude-form">
                      <span>문제 구간 제외 (원본 초)</span>
                      <input
                        aria-label="제외 시작 초"
                        type="number"
                        min="0"
                        step=".1"
                        value={exclusion.start}
                        onChange={(e) =>
                          setExclusion({
                            ...exclusion,
                            start: Number(e.target.value),
                          })
                        }
                      />
                      <span>~</span>
                      <input
                        aria-label="제외 끝 초"
                        type="number"
                        min="0"
                        step=".1"
                        value={exclusion.end}
                        onChange={(e) =>
                          setExclusion({
                            ...exclusion,
                            end: Number(e.target.value),
                          })
                        }
                      />
                      <button
                        className="secondary"
                        disabled={busy || exclusion.end <= exclusion.start}
                        onClick={() =>
                          task(async () => {
                            setProject(
                              await api<Project>(
                                `/projects/${project.id}/exclude`,
                                {
                                  method: "POST",
                                  body: JSON.stringify(exclusion),
                                },
                              ),
                            );
                            setStep(1);
                          })
                        }
                      >
                        제외 추가
                      </button>
                    </div>
                  </div>
                  {project.exclusions.length > 0 && (
                    <div className="small-note">
                      제외 요청{" "}
                      {project.exclusions
                        .map((x) => `${x.start}~${x.end}초`)
                        .join(", ")}{" "}
                      · 문장 중간이 잘리지 않도록 발화 전체로 확장합니다.{" "}
                      <button
                        className="text-button"
                        onClick={() =>
                          task(async () => {
                            setProject(
                              await api<Project>(
                                `/projects/${project.id}/exclude`,
                                { method: "DELETE" },
                              ),
                            );
                            setStep(1);
                          })
                        }
                      >
                        제외 초기화
                      </button>
                    </div>
                  )}
                </section>
                <div className="delivery-grid">
                  <section className="panel copy-panel">
                    <div className="mini-label">게시 문구 · 추천 1안</div>
                    <h3>{project.metadata?.title}</h3>
                    <p>{project.metadata?.description}</p>
                    <div className="tags">
                      {project.metadata?.tags.map((t) => (
                        <span key={t}>{t}</span>
                      ))}
                    </div>
                    <button
                      className="text-button"
                      onClick={() =>
                        task(async () =>
                          navigator.clipboard.writeText(
                            `${project.metadata?.title}\n\n${project.metadata?.description}\n\n${project.metadata?.tags.join(" ")}`,
                          ),
                        )
                      }
                    >
                      문구 복사
                    </button>
                  </section>
                  <section className="panel export-panel">
                    <div className="mini-label">완료 묶음</div>
                    <h3>검수부터 전달까지, 한 번에.</h3>
                    <p>
                      가로·세로 MP4 / SRT / 표지 / 게시 문구
                      <br />
                      출처 CSV / 편집 로그 / 검수 보고
                    </p>
                    <div>
                      <a
                        className="secondary"
                        href={`/api/projects/${project.id}/export?kind=review`}
                      >
                        <Download size={17} />
                        검수용 ZIP
                      </a>
                      {project.review.release_allowed ? (
                        <a
                          className="primary"
                          href={`/api/projects/${project.id}/export?kind=release`}
                        >
                          <Download size={17} />
                          배포용 ZIP
                        </a>
                      ) : (
                        <button className="primary" disabled>
                          <LockKeyhole size={16} />
                          배포용 잠김
                        </button>
                      )}
                    </div>
                    <small>
                      {blocking.length
                        ? "중요 확인 항목을 해결하면 배포용 묶음이 열립니다."
                        : "최종 게시 범위와 개인정보는 담당자가 확인해 주세요."}
                    </small>
                  </section>
                </div>
                <details className="limitations">
                  <summary>검수의 범위와 기술적 제한</summary>
                  {project.review.limitations.map((x) => (
                    <p key={x}>{x}</p>
                  ))}
                  {project.review.ai_summaries?.map((x, i) => (
                    <p key={i}>{x}</p>
                  ))}
                </details>
              </>
            ))}
          <footer className="page-footer">
            <span>공공영상 제작소 · 강동엽</span>
            <span>
              직접 게시하지 않습니다. 원본과 자료는 이 PC에 보관됩니다.
            </span>
          </footer>
        </div>
      </main>
    </div>
  );
}
function AssetRow({
  asset,
  disabled,
  save,
  remove,
}: {
  asset: Asset;
  disabled: boolean;
  save: (a: Asset) => void;
  remove: () => void;
}) {
  const [value, setValue] = useState(asset);
  useEffect(() => setValue(asset), [asset]);
  return (
    <div className="asset-row">
      <div className="asset-name">
        <span className="file-icon">
          {asset.kind === "video" ? (
            <Film size={19} />
          ) : asset.kind === "photo" ? (
            <Image size={19} />
          ) : (
            <FileText size={19} />
          )}
        </span>
        <div>
          <b>{asset.name}</b>
          <small>
            {kindLabel[asset.kind]} · {(asset.size / 1024 / 1024).toFixed(1)} MB
          </small>
        </div>
        <button
          className="icon-button"
          title="입력에서 제거"
          disabled={disabled}
          onClick={remove}
        >
          <X size={16} />
        </button>
      </div>
      <div className="asset-fields">
        <input
          aria-label={`${asset.name} 출처`}
          placeholder="출처·발행기관·자료명"
          value={value.source}
          onChange={(e) => setValue({ ...value, source: e.target.value })}
        />
        <label>
          <input
            type="checkbox"
            checked={value.rights}
            onChange={(e) => setValue({ ...value, rights: e.target.checked })}
          />
          사용 권한
        </label>
        {asset.kind === "document" && (
          <label>
            <input
              type="checkbox"
              checked={value.official}
              onChange={(e) =>
                setValue({ ...value, official: e.target.checked })
              }
            />
            공식 자료
          </label>
        )}
        <button
          className="secondary compact"
          disabled={disabled}
          onClick={() => save(value)}
        >
          저장
        </button>
      </div>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
