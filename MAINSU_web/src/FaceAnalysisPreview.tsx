import { useEffect, useRef, useState, type ReactNode } from "react";

type CameraState = "idle" | "requesting" | "playing" | "failed";

export function FaceAnalysisSetup({ selected, onSelect, consent, onConsent, cameraIcon }: {
  selected: boolean;
  onSelect: (selected: boolean) => void;
  consent: boolean;
  onConsent: (consent: boolean) => void;
  cameraIcon: ReactNode;
}) {
  const [camera, setCamera] = useState<CameraState>("idle");
  const stream = useRef<MediaStream | null>(null);
  const video = useRef<HTMLVideoElement | null>(null);
  const operation = useRef(0);

  function releaseCamera() {
    operation.current += 1;
    stream.current?.getTracks().forEach(track => track.stop());
    stream.current = null;
    if (video.current) video.current.srcObject = null;
  }

  useEffect(() => releaseCamera, []);

  function updateConsent(next: boolean) {
    if (!next) {
      releaseCamera();
      setCamera("idle");
    }
    onConsent(next);
  }

  function select(next: boolean) {
    if (!next) updateConsent(false);
    onSelect(next);
  }

  async function checkCamera() {
    if (!consent) return;
    releaseCamera();
    const request = operation.current;
    setCamera("requesting");
    try {
      const next = await navigator.mediaDevices.getUserMedia({video: true, audio: false});
      if (request !== operation.current || !video.current) {
        next.getTracks().forEach(track => track.stop());
        return;
      }
      stream.current = next;
      const track = next.getVideoTracks()[0];
      track.addEventListener("ended", () => {
        if (request !== operation.current) return;
        releaseCamera();
        setCamera("failed");
      }, { once: true });
      video.current.srcObject = next;
      await video.current.play();
      if (request === operation.current) setCamera("playing");
    } catch {
      if (request === operation.current) {
        releaseCamera();
        setCamera("failed");
      }
    }
  }

  return <section className="face-setup" aria-labelledby="face-setup-title">
    <div className="face-setup-header">
      <span className="device-icon" aria-hidden="true">{cameraIcon}</span>
      <div>
        <h3 id="face-setup-title">面部行為分析 <span>選用</span></h3>
        <p>語音面試選用。面部行為獨立呈現，不計入總分。</p>
      </div>
    </div>
    <fieldset className="face-choice">
      <legend>本場是否使用面部分析</legend>
      <label>
        <input type="radio" name="face-analysis" checked={!selected} onChange={() => select(false)} />
        <span><strong>略過面部分析</strong><small>攝影機保持關閉，照常進行語音面試。</small></span>
      </label>
      <label>
        <input type="radio" name="face-analysis" checked={selected} onChange={() => select(true)} />
        <span><strong>啟用面部分析</strong><small>先檢查攝影機、取景位置與光線。</small></span>
      </label>
    </fieldset>
    {selected && <label className="face-consent">
      <input type="checkbox" checked={consent} onChange={event => updateConsent(event.target.checked)} />
      <span>我同意本場開啟攝影機，了解畫面僅在本機顯示，影像不會上傳或保存。</span>
    </label>}
    {selected && <div className="face-device-check">
      <div className="face-viewfinder">
        <video ref={video} muted playsInline aria-label="本機攝影機預覽" />
        <div className="face-viewfinder-guide" aria-hidden="true" />
        {camera !== "playing" && <span>{camera === "requesting" ? "等待攝影機權限" : "攝影機預覽"}</span>}
      </div>
      <div className="face-device-copy">
        <h4>檢查攝影機與環境</h4>
        <ul>
          <li><span>攝影機</span><strong role="status">{camera === "playing" ? "已開啟" : camera === "failed" ? "無法開啟" : camera === "requesting" ? "檢查中" : "待檢查"}</strong></li>
          <li><span>臉部位置</span><small>請讓臉位於取景框中央</small></li>
          <li><span>光線</span><small>請面向光源，避免背光</small></li>
        </ul>
        {camera === "failed" && <p role="alert">請確認瀏覽器權限或攝影機連線。你也可以略過這一步繼續面試。</p>}
        <button type="button" className="btn btn-secondary" disabled={!consent || camera === "requesting"}
          onClick={camera === "playing" ? () => {releaseCamera(); setCamera("idle");} : checkCamera}>
          {camera === "playing" ? "關閉測試畫面" : camera === "requesting" ? "檢查中…" : camera === "failed" ? "重新檢查" : "檢查攝影機"}
        </button>
        {!consent && <p>勾選同意後即可檢查攝影機。你也可以關閉攝影機繼續面試。</p>}
      </div>
    </div>}
    <details className="face-privacy">
      <summary>攝影機與資料使用說明</summary>
      <p>攝影機畫面僅在本機顯示，影像不會上傳或保存。你可以隨時關閉攝影機。</p>
      <p>目前可檢查攝影機畫面，面部行為偵測尚未開放。</p>
    </details>
  </section>;
}

const behaviors = ["眨眼", "眼神飄移", "抿嘴唇", "頭部轉向", "低頭", "面部不在畫面"];

export function FaceAnalysisReportPreview() {
  const [showEvents, setShowEvents] = useState(false);
  return <>
    <div className="card-title">
      <div>
        <h2>面部行為分析</h2>
        <p>未評估 · 這場沒有面部行為資料</p>
      </div>
    </div>
    <div className="face-report-switch" role="group" aria-label="面部行為檢視方式">
      <button type="button" aria-pressed={!showEvents} onClick={() => setShowEvents(false)}>整場統計</button>
      <button type="button" aria-pressed={showEvents} onClick={() => setShowEvents(true)}>逐題事件</button>
    </div>
    {showEvents
      ? <div className="face-report-table"><table>
          <thead><tr><th scope="col">題號</th><th scope="col">作答時間點</th><th scope="col">觀察項目</th><th scope="col">持續時間</th></tr></thead>
          <tbody><tr><td colSpan={4}>這場沒有可顯示的面部行為事件。</td></tr></tbody>
        </table></div>
      : <div className="face-report-table">
        <table>
          <thead><tr><th scope="col">觀察項目</th><th scope="col">次數</th><th scope="col">頻率（次／分鐘）</th><th scope="col">總持續時間</th></tr></thead>
          <tbody>{behaviors.map(behavior => <tr key={behavior}><th scope="row">{behavior}</th><td>—</td><td>—</td><td>—</td></tr>)}</tbody>
        </table>
      </div>}
    <p className="privacy-note">面部行為只呈現觀察紀錄，無法據以判斷情緒、緊張程度或誠實與否，也不計入總分。</p>
  </>;
}
