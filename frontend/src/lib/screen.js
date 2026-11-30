import { useEffect, useRef, useState } from "react";
// Shows Sahayak a screen (computers) or the camera (phones). The browser asks permission every time; the person can stop at any time.
export function useScreen() {
  const [on, setOn] = useState(false);
  const [kind, setKind] = useState("screen");
  const [surface, setSurface] = useState("");   // monitor | window | browser: what the person chose to share
  const videoRef = useRef(null), streamRef = useRef(null);
  const stop = () => { streamRef.current?.getTracks().forEach((t) => t.stop()); streamRef.current = null; setOn(false); };
  const start = async (k = "screen") => {
    try {
      const s = k === "camera"
        ? await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 } }, audio: false })
        : await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false, selfBrowserSurface: "exclude" });   // Sahayak's own tab is not offered
      stop(); streamRef.current = s; s.getVideoTracks()[0].onended = stop; setKind(k); setSurface(k === "screen" ? s.getVideoTracks()[0].getSettings?.().displaySurface || "" : ""); setOn(true); return true;
    } catch { return false; }   // the person cancelled or denied
  };
  const capture = () => {   // one JPEG frame (sent about once a second)
    const v = videoRef.current;
    if (!v || !v.videoWidth) return null;
    const w = Math.min(800, v.videoWidth), h = Math.round((v.videoHeight * w) / v.videoWidth);
    const c = document.createElement("canvas"); c.width = w; c.height = h;
    c.getContext("2d").drawImage(v, 0, 0, w, h);
    return c.toDataURL("image/jpeg", 0.6).split(",")[1];
  };
  const sampleCanvas = useRef(null);
  const sample = () => {   // a 256x144 colour copy (RGBA), used only to notice that the screen changed
    const v = videoRef.current;
    if (!v || !v.videoWidth) return null;
    const c = sampleCanvas.current || (sampleCanvas.current = document.createElement("canvas"));
    c.width = 256; c.height = 144;
    const x = c.getContext("2d", { willReadFrequently: true });
    x.imageSmoothingQuality = "high"; x.drawImage(v, 0, 0, 256, 144);
    return x.getImageData(0, 0, 256, 144).data;
  };
  useEffect(() => { if (on && videoRef.current) videoRef.current.srcObject = streamRef.current; }, [on]);
  useEffect(() => () => stop(), []);
  return { on, kind, surface, start, stop, capture, sample, videoRef };
}
