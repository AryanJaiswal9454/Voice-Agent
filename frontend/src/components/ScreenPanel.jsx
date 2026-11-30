export default function ScreenPanel({ U, screen, canScreen, onShare, onPickFile, fileBusy }) {
  return (
    <aside className="panel">
      <h2>{U.panel_title}</h2>
      <video ref={screen.videoRef} autoPlay muted playsInline className={screen.on ? "vid" : "vid hidden"} />
      {screen.on ? (
        <>
          <p className="livetag">● {screen.kind === "camera" ? U.cam_live : U.live}</p>
          {screen.surface === "monitor" && <p className="warn">{U.share_whole}</p>}
          <button className="pbtn" onClick={screen.stop}>{U.stop_share}</button>
        </>
      ) : (
        <>
          {canScreen && (<><p>{U.screen_note}</p><button className="pbtn big" onClick={() => onShare("screen")}>{U.share}</button></>)}
          <p>{U.cam_note}</p>
          <button className={`pbtn ${canScreen ? "" : "big"}`} onClick={() => onShare("camera")}>📷 {U.cam_btn}</button>
        </>
      )}
      {canScreen && <p className="tip">{U.tip}</p>}
      <hr />
      <p>{U.file_note}</p>
      <button className="pbtn" onClick={onPickFile} disabled={fileBusy}>{fileBusy ? U.file_busy : `📎 ${U.file_btn}`}</button>
    </aside>
  );
}
