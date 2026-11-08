import React, { useEffect, useState } from "react";
import QRCode from "qrcode";
import { CheckCircle2, Copy, Download, KeyRound, ShieldCheck } from "lucide-react";

export async function buildLocalOtpAuthSvgDataUrl(otpauthUri: string): Promise<string> {
  const toStringFn =
    typeof QRCode.toString === "function"
      ? QRCode.toString
      : (QRCode as unknown as { default: typeof QRCode }).default.toString;
  const svgMarkup = await toStringFn(otpauthUri, {
    type: "svg",
    margin: 1,
    width: 192,
    errorCorrectionLevel: "M",
  });
  return `data:image/svg+xml;utf8,${encodeURIComponent(svgMarkup)}`;
}

export const LocalMfaQrSetupPanel: React.FC<{
  otpauthUri: string;
  secret: string;
  accountName: string;
  issuer: string;
  code: string;
  onCodeChange: (value: string) => void;
  onConfirm: (e: React.FormEvent) => void | Promise<void>;
  onCancel?: () => void;
  busy?: boolean;
  submitLabel?: string;
}> = ({
  otpauthUri,
  secret,
  accountName,
  issuer,
  code,
  onCodeChange,
  onConfirm,
  onCancel,
  busy = false,
  submitLabel = "Verify & Enable MFA",
}) => {
  const [qrDataUrl, setQrDataUrl] = useState<string | null>(null);
  const [copiedSecret, setCopiedSecret] = useState(false);

  useEffect(() => {
    let active = true;
    setQrDataUrl(null);
    void buildLocalOtpAuthSvgDataUrl(otpauthUri)
      .then((url) => {
        if (active) setQrDataUrl(url);
      })
      .catch(() => {
        if (active) setQrDataUrl(null);
      });
    return () => {
      active = false;
    };
  }, [otpauthUri]);

  const handleCopySecret = async () => {
    try {
      if (navigator?.clipboard?.writeText) {
        await navigator.clipboard.writeText(secret);
        setCopiedSecret(true);
        window.setTimeout(() => setCopiedSecret(false), 2000);
      }
    } catch {
      // Clipboard optional in restricted environments
    }
  };

  return (
    <div
      data-testid="mfa-enrollment-setup-panel"
      style={{
        border: "1px solid var(--border)",
        borderRadius: 8,
        padding: 16,
        background: "var(--surface-subtle, #f8fafc)",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 10 }}>
        <ShieldCheck size={16} style={{ color: "var(--primary, #1d4ed8)" }} />
        <span style={{ fontWeight: 600, fontSize: 14 }}>
          Configure Authenticator App ({issuer})
        </span>
      </div>
      <p style={{ fontSize: 12.5, color: "var(--text-secondary)", margin: "0 0 12px 0" }}>
        Scan the QR code below with an RFC 6238 authenticator app (e.g., Ente Auth, 1Password,
        Bitwarden, Google Authenticator, or Microsoft Authenticator) for{" "}
        <strong>{accountName}</strong>, or enter the setup key manually.
      </p>

      <div
        style={{
          display: "flex",
          gap: 16,
          flexWrap: "wrap",
          alignItems: "center",
          marginBottom: 14,
        }}
      >
        <div
          style={{
            width: 196,
            height: 196,
            borderRadius: 8,
            border: "1px solid var(--border)",
            background: "#ffffff",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            padding: 4,
          }}
        >
          {qrDataUrl ? (
            <img
              src={qrDataUrl}
              alt="Authenticator TOTP QR code generated locally"
              data-testid="mfa-local-qr-image"
              width={184}
              height={184}
              style={{ display: "block" }}
            />
          ) : (
            <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
              Generating local QR…
            </span>
          )}
        </div>

        <div style={{ flex: 1, minWidth: 210 }}>
          <div className="field-label" style={{ marginBottom: 4 }}>
            Manual Setup Key (Base32 · SHA-1 · 6 digits · 30s)
          </div>
          <div style={{ display: "flex", gap: 6, alignItems: "center", marginBottom: 8 }}>
            <code
              data-testid="mfa-manual-secret-key"
              style={{
                padding: "6px 10px",
                background: "#ffffff",
                border: "1px solid var(--border)",
                borderRadius: 6,
                fontSize: 12.5,
                letterSpacing: "0.06em",
                wordBreak: "break-all",
                flex: 1,
              }}
            >
              {secret}
            </code>
            <button
              type="button"
              className="btn btn-xs"
              onClick={() => void handleCopySecret()}
              title="Copy manual setup key"
            >
              <Copy size={12} /> {copiedSecret ? "Copied" : "Copy"}
            </button>
          </div>
          <div style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
            This secret is generated in-memory and never transmitted to external QR services.
          </div>
        </div>
      </div>

      <form onSubmit={onConfirm}>
        <label className="field-label" htmlFor="mfa-enroll-totp-code">
          Enter 6-Digit Authenticator Code to Confirm
        </label>
        <div style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 4, flexWrap: "wrap" }}>
          <input
            id="mfa-enroll-totp-code"
            data-testid="mfa-enroll-code-input"
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={6}
            className="input"
            style={{ width: 170, fontFamily: "monospace", letterSpacing: "0.18em", fontSize: 15 }}
            placeholder="000000"
            value={code}
            onChange={(e) => onCodeChange(e.target.value.replace(/\D+/g, "").slice(0, 6))}
            disabled={busy}
            required
          />
          <button
            type="submit"
            className="btn btn-primary"
            data-testid="mfa-enroll-confirm-btn"
            disabled={busy || code.length !== 6}
          >
            {busy ? "Verifying…" : submitLabel}
          </button>
          {onCancel && (
            <button
              type="button"
              className="btn"
              onClick={onCancel}
              disabled={busy}
            >
              Cancel
            </button>
          )}
        </div>
      </form>
    </div>
  );
};

export const OneTimeRecoveryCodesPanel: React.FC<{
  codes: string[];
  onAcknowledge: () => void;
  acknowledgeLabel?: string;
}> = ({
  codes,
  onAcknowledge,
  acknowledgeLabel = "I Have Saved My Recovery Codes",
}) => {
  const [copied, setCopied] = useState(false);

  const handleCopyAll = async () => {
    try {
      if (navigator?.clipboard?.writeText) {
        await navigator.clipboard.writeText(codes.join("\n"));
        setCopied(true);
        window.setTimeout(() => setCopied(false), 2000);
      }
    } catch {
      // Ignore clipboard failures in headless environments
    }
  };

  const handleDownloadTxt = () => {
    const text = [
      "TMU CAT Studio — Single-Use MFA Recovery Codes",
      "Keep these codes in a secure password manager. Each code can be used once.",
      "",
      ...codes,
      "",
    ].join("\n");
    const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "tmu-cat-mfa-recovery-codes.txt";
    a.rel = "noopener";
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 500);
  };

  return (
    <div
      data-testid="mfa-recovery-codes-once-panel"
      style={{
        border: "1px solid #f59e0b",
        borderRadius: 8,
        padding: 16,
        background: "#fffbeb",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
        <KeyRound size={16} style={{ color: "#b45309" }} />
        <span style={{ fontWeight: 700, fontSize: 14, color: "#78350f" }}>
          Save Your 10 Single-Use Recovery Codes Now
        </span>
      </div>
      <p style={{ fontSize: 12.5, color: "#92400e", margin: "0 0 12px 0" }}>
        These recovery codes are displayed <strong>only once</strong> and are never stored in
        plaintext. Store them in an encrypted password manager so you can sign in if you lose
        access to your authenticator device.
      </p>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fill, minmax(150px, 1fr))",
          gap: 8,
          marginBottom: 12,
        }}
      >
        {codes.map((c) => (
          <code
            key={c}
            data-testid="mfa-recovery-code-item"
            style={{
              padding: "6px 10px",
              background: "#ffffff",
              border: "1px solid #fde68a",
              borderRadius: 6,
              fontSize: 12.5,
              fontWeight: 600,
              textAlign: "center",
              letterSpacing: "0.05em",
            }}
          >
            {c}
          </code>
        ))}
      </div>

      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <button type="button" className="btn btn-xs" onClick={() => void handleCopyAll()}>
          <Copy size={12} /> {copied ? "Copied All" : "Copy Codes"}
        </button>
        <button type="button" className="btn btn-xs" onClick={handleDownloadTxt}>
          <Download size={12} /> Download .txt
        </button>
        <button
          type="button"
          className="btn btn-primary"
          data-testid="mfa-recovery-acknowledge-btn"
          onClick={onAcknowledge}
        >
          <CheckCircle2 size={14} /> {acknowledgeLabel}
        </button>
      </div>
    </div>
  );
};
