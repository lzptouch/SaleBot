import { useRef } from "react";
import { Button } from "./index";

/** 对话页共享的图片选择与发送控件（供销售顾问与在线客服复用）。 */
export function ChatImageUploader({
  file,
  onFileChange,
  onSend,
  sending = false,
  disabled = false,
  hint = "支持图片 OCR 与视觉理解",
}: {
  file: File | null;
  onFileChange: (file: File | null) => void;
  onSend: () => void | Promise<void>;
  sending?: boolean;
  disabled?: boolean;
  hint?: string;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  return (
    <>
      <input
        ref={inputRef}
        type="file"
        accept="image/*"
        aria-label="选择图片"
        onChange={(event) => onFileChange(event.target.files?.[0] ?? null)}
      />
      <Button
        variant="secondary"
        disabled={!file || sending || disabled}
        onClick={() => {
          void onSend();
          if (inputRef.current) inputRef.current.value = "";
        }}
      >
        {sending ? "识别中…" : "发送图片"}
      </Button>
      <span className="app-small app-muted">{hint}</span>
    </>
  );
}
