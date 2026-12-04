import { useState, type FormEvent } from "react";
import { teacherWorkspaceApi, type TeacherAccountProfile } from "../../../shared/api/teacherWorkspaceApi";

export function TeacherNameForm({ initialName = "", onSaved, onCancel, cancelLabel = "Huỷ" }: {
  initialName?: string; onSaved: (profile: TeacherAccountProfile) => void; onCancel: () => void; cancelLabel?: string;
}) {
  const [name, setName] = useState(initialName);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault();
    const normalized = name.trim().replace(/\s+/gu, " ");
    if (/[\p{Cc}\p{Cf}@]/u.test(name) || [...normalized].length < 2 || [...normalized].length > 80) {
      setError("Họ tên phải có từ 2 đến 80 ký tự, không chứa @ hoặc ký tự điều khiển.");
      return;
    }
    setSaving(true);
    setError("");
    try { onSaved(await teacherWorkspaceApi.updateProfile(normalized)); }
    catch { setError("Không thể lưu họ tên. Vui lòng thử lại sau."); }
    finally { setSaving(false); }
  }
  return <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
    <label htmlFor="teacher-display-name">Họ tên</label>
    <input id="teacher-display-name" className="tw-input" autoFocus value={name} onChange={(event) => setName(event.target.value)} disabled={saving} />
    {error && <p role="alert">{error}</p>}
    <div style={{ display: "flex", gap: 10, justifyContent: "flex-end", marginTop: 6 }}><button className="s2l-button is-primary" type="submit" disabled={saving}>Lưu</button>
      <button className="s2l-button" type="button" disabled={saving} onClick={onCancel}>{cancelLabel}</button></div>
  </form>;
}
