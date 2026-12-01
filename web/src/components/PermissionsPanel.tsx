import { useEffect, useRef, useState } from "react";
import { deleteCampaign } from "../api";
import { permissionOptions } from "../permissions";
import { useStore } from "../store";
import { wsClient } from "../ws";
import "./permissions.css";

export default function PermissionsPanel() {
  const dialog = useRef<HTMLDialogElement>(null);
  const dm = useStore((s) => s.role === "dm");
  const campaign = useStore((s) => s.campaignName);
  const members = useStore((s) => s.permissionMembers);
  const own = useStore((s) => s.permissions);
  const connected = useStore((s) => s.connected);
  const pending = useStore((s) => s.permissionPending);
  const error = useStore((s) => s.permissionError);
  const [selectedId, setSelectedId] = useState("");
  const [deleteError, setDeleteError] = useState("");
  const [deleting, setDeleting] = useState(false);
  const selected = members.find((m) => m.id === selectedId) ?? members[0];
  const grants = dm ? selected?.permissions ?? [] : own;
  const title = dm ? "Permisos de la mesa" : "Mis permisos";

  useEffect(() => {
    if (!connected) dialog.current?.close();
  }, [connected]);

  async function removeCampaign() {
    if (!window.confirm(`¿Borrar definitivamente «${campaign}» con todas sus escenas, objetos y archivos?`)) return;
    setDeleting(true);
    try {
      await deleteCampaign(useStore.getState().token);
      dialog.current?.close();
    } catch {
      setDeleteError("No se pudo borrar la campaña. Revisá tu conexión y tus permisos.");
    } finally {
      setDeleting(false);
    }
  }

  return <>
    <button className="mini permission-trigger" aria-haspopup="dialog" disabled={!connected}
      onClick={() => { setDeleteError(""); dialog.current?.showModal(); }}>
      <span className="permission-lock" aria-hidden="true" />{dm ? "Permisos" : "Mis permisos"}
    </button>
    <dialog ref={dialog} className="permissions-dialog" aria-labelledby="permissions-title"
      onKeyDown={(e) => e.stopPropagation()}
      onClick={(e) => { if (e.target === dialog.current) dialog.current?.close(); }}>
      <div className="permissions-shell">
        <header className="permissions-header">
          <span className="permission-emblem" aria-hidden="true"><span className="permission-lock" /></span>
          <div><h2 id="permissions-title">{title}</h2><p>{campaign}</p></div>
          <button type="button" className="permissions-close" aria-label="Cerrar permisos" onClick={() => dialog.current?.close()}>×</button>
        </header>
        <div className={dm ? "permissions-body" : "permissions-body personal"}>
          {dm && <aside className="permission-members" aria-label="Jugadores">
            <h3>Jugadores <span>{members.length}</span></h3>
            {members.map((m) => <button type="button" key={m.id} aria-pressed={m.id === selected?.id}
              className="permission-member" onClick={() => setSelectedId(m.id)}>
              <span className="permission-avatar" aria-hidden="true">{Array.from(m.name)[0]?.toUpperCase()}</span>
              <span className="permission-person"><b>{m.name}{members.some((other) => other.id !== m.id && other.name === m.name) && ` · ${m.id.slice(0, 4)}`}</b><small>
                <i className={m.online ? "online" : ""} />{m.online ? "En línea" : "Sin conexión"}
              </small></span>
            </button>)}
          </aside>}
          <section className="permission-controls" aria-label={dm ? "Acciones delegadas" : "Acciones habilitadas"}>
            {dm && !selected ? <div className="permissions-empty">
              <h3>Esperando jugadores</h3><p>Cuando alguien entre con el enlace de jugador, vas a poder elegir qué puede hacer.</p>
            </div> : <>
              <div className="permission-section-title">
                <h3>{dm ? selected?.name : "Acciones habilitadas"}</h3>
                <span role="status">{pending ? "Guardando…" : `${grants.length} de ${permissionOptions.length}`}</span>
              </div>
              <p className="permission-hint">{dm ? "Elegí qué puede hacer en esta campaña. Los cambios se aplican al instante." : "Tu DM elige qué acciones adicionales podés usar en esta campaña."}</p>
              {!dm && !own.length && <p className="permissions-empty">Jugás con los permisos habituales de jugador.</p>}
              {permissionOptions.filter((p) => dm || own.includes(p.key)).map((p) => (
                <div key={p.key} className={p.key === "deleteCampaign" ? "permission-row sensitive" : "permission-row"}>
                  <div><label htmlFor={`grant-${p.key}`}>{p.title}</label><small id={`detail-${p.key}`}>{p.detail}</small></div>
                  {dm && selected && <input id={`grant-${p.key}`} className="permission-switch" type="checkbox" role="switch"
                    checked={grants.includes(p.key)} aria-describedby={`detail-${p.key}`} disabled={!connected || !!pending}
                    onChange={(e) => wsClient.setPermission(selected.id, p.key, e.target.checked)} />}
                  {!dm && p.key === "deleteCampaign" && <button className="danger mini" disabled={deleting || !connected} onClick={removeCampaign}>Borrar…</button>}
                </div>
              ))}
              {(error || deleteError) && <p className="error" role="alert">{error || deleteError}</p>}
            </>}
          </section>
        </div>
      </div>
    </dialog>
  </>;
}
