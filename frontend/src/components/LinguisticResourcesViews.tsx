import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  BookOpen,
  Database,
  Download,
  Plus,
  Search,
  Trash2,
  Upload,
} from "lucide-react";
import { api, downloadAuthenticatedFile } from "../api/client";
import { useRouter } from "../router";
import { isOrgManagerRole } from "../types/cat";
import type {
  TermConceptItem,
  TermbaseResource,
  TmEntryItem,
  TmResource,
  UserRole,
} from "../types/cat";

/* ═══════════════════════════════════════════════════════════════════════════
   DEDICATED TRANSLATION MEMORY WORKSPACE (/resources/tm — Area F)
   ═══════════════════════════════════════════════════════════════════════════ */

export const TmManagementView: React.FC<{ currentRole: UserRole }> = ({
  currentRole,
}) => {
  const { searchParams } = useRouter();
  const [tms, setTms] = useState<TmResource[]>([]);
  const [selectedTmId, setSelectedTmId] = useState<string | null>(
    () => searchParams.get("tmId")
  );
  const [entries, setEntries] = useState<TmEntryItem[]>([]);
  const [totalEntries, setTotalEntries] = useState(0);
  const [search, setSearch] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [exportingTmx, setExportingTmx] = useState(false);

  // Create TM form
  const [newName, setNewName] = useState("");
  const [srcLoc, setSrcLoc] = useState("en-US");
  const [tgtLoc, setTgtLoc] = useState("fa-AF");

  // Manual Entry form
  const [entrySrc, setEntrySrc] = useState("");
  const [entryTgt, setEntryTgt] = useState("");
  const [conflictPolicy, setConflictPolicy] = useState("keep_existing");
  const tmxInputRef = useRef<HTMLInputElement | null>(null);

  const canManageResources = isOrgManagerRole(currentRole);
  const canDeleteResource = canManageResources;
  const canEditEntry = canManageResources;

  const loadTms = useCallback(async () => {
    try {
      const res = await api.listTms();
      setTms(res.items);
      if (!selectedTmId && res.items.length > 0) {
        setSelectedTmId(res.items[0].id);
      }
    } catch {
      // Keep the current list on transient load failures (mirrors loadEntries) and
      // never let a late/stray request surface as an unhandled rejection.
    }
  }, [selectedTmId]);

  const loadEntries = useCallback(async () => {
    if (!selectedTmId) {
      setEntries([]);
      setTotalEntries(0);
      return;
    }
    try {
      const res = await api.listTmEntries(selectedTmId, search);
      setEntries(res.items);
      setTotalEntries(res.total);
    } catch {
      setEntries([]);
    }
  }, [selectedTmId, search]);

  useEffect(() => {
    void loadTms();
  }, [loadTms]);

  useEffect(() => {
    void loadEntries();
  }, [loadEntries]);

  const activeTm = tms.find((t) => t.id === selectedTmId) || null;

  const handleExportTmx = async (tmId: string) => {
    setExportingTmx(true);
    setError(null);
    try {
      await downloadAuthenticatedFile(`/api/v1/tms/${tmId}/export-tmx`, {
        fallbackFilename: `${tmId.slice(0, 8)}_memory.tmx`,
        expectedExtension: ".tmx",
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "TMX export failed.");
    } finally {
      setExportingTmx(false);
    }
  };

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1 className="page-title">Translation Memories</h1>
          <p className="page-subtitle">
            Manage bilingual TM vaults, TMX 1.4b import/export conflict policies, manual TU curation, and FTS5 concordance indexing.
          </p>
        </div>
      </div>

      {message && <div className="banner banner-success">{message}</div>}
      {error && <div className="banner banner-error">{error}</div>}

      <div style={{ display: "grid", gridTemplateColumns: "320px minmax(0, 1fr)", gap: 16, alignItems: "start" }}>
        {/* Left Pane: TM Vault List & Provisioning */}
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div className="card">
            <div className="card-header">
              <h2 className="card-title">TM Vaults ({tms.length})</h2>
            </div>
            <div style={{ padding: 8, display: "flex", flexDirection: "column", gap: 4 }}>
              {tms.map((tm) => (
                <button
                  key={tm.id}
                  type="button"
                  className="btn"
                  style={{
                    justifyContent: "space-between",
                    height: "auto",
                    padding: "8px 10px",
                    background: tm.id === selectedTmId ? "var(--blue-100)" : "var(--bg-surface)",
                    borderColor: tm.id === selectedTmId ? "var(--blue-600)" : "var(--border)",
                  }}
                  onClick={() => setSelectedTmId(tm.id)}
                >
                  <div style={{ textAlign: "left" }}>
                    <div style={{ fontWeight: 600 }}>{tm.name}</div>
                    <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>
                      {tm.source_locale} → {tm.target_locale}
                    </div>
                  </div>
                  <span className="badge">{tm.entry_count} TUs</span>
                </button>
              ))}
            </div>
          </div>

          {canManageResources && (
            <div className="card">
              <div className="card-header">
                <h2 className="card-title">Create Translation Memory</h2>
              </div>
              <form
                className="card-body"
                onSubmit={async (e) => {
                  e.preventDefault();
                  if (!newName.trim()) return;
                  const created = await api.createTm({
                    name: newName.trim(),
                    source_locale: srcLoc,
                    target_locale: tgtLoc,
                  });
                  setNewName("");
                  setSelectedTmId(created.id);
                  await loadTms();
                }}
              >
                <div style={{ marginBottom: 8 }}>
                  <label className="field-label">TM Name</label>
                  <input
                    className="input"
                    placeholder="e.g., Legal Master EN-FA"
                    value={newName}
                    onChange={(e) => setNewName(e.target.value)}
                    required
                  />
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6, marginBottom: 10 }}>
                  <input
                    className="input"
                    value={srcLoc}
                    onChange={(e) => setSrcLoc(e.target.value)}
                    placeholder="en-US"
                  />
                  <input
                    className="input"
                    value={tgtLoc}
                    onChange={(e) => setTgtLoc(e.target.value)}
                    placeholder="fa-AF"
                  />
                </div>
                <button type="submit" className="btn btn-primary" style={{ width: "100%" }}>
                  <Plus size={14} /> Create TM
                </button>
              </form>
            </div>
          )}
        </div>

        {/* Right Pane: TM Entry Explorer, TMX Import/Export & Manual Curation */}
        <div className="card">
          {!activeTm ? (
            <div className="card-body" style={{ color: "var(--text-secondary)" }}>
              {canManageResources
                ? "Select or create a Translation Memory on the left to inspect translation units."
                : "Select an assigned project Translation Memory on the left to inspect translation units."}
            </div>
          ) : (
            <>
              <div className="card-header">
                <div>
                  <h2 className="card-title" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <Database size={15} /> {activeTm.name}
                  </h2>
                  <div style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                    {activeTm.source_locale} → {activeTm.target_locale} · {totalEntries} indexed unit(s)
                  </div>
                </div>

                {canManageResources && (
                  <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                    <select
                      aria-label="TMX conflict policy"
                      className="select"
                      style={{ width: 155, height: 30, fontSize: 12 }}
                      value={conflictPolicy}
                      onChange={(e) => setConflictPolicy(e.target.value)}
                    >
                      <option value="keep_existing">TMX: Keep Existing</option>
                      <option value="overwrite_with_imported">TMX: Overwrite Existing</option>
                      <option value="keep_both_unapproved">TMX: Keep Variants</option>
                    </select>
                    <button
                      type="button"
                      className="btn btn-xs"
                      onClick={() => tmxInputRef.current?.click()}
                    >
                      <Upload size={12} /> Import TMX
                    </button>
                    <input
                      ref={tmxInputRef}
                      type="file"
                      accept=".tmx,.xml"
                      style={{ display: "none" }}
                      onChange={async (e) => {
                        const f = e.target.files?.[0];
                        if (!f) return;
                        try {
                          const r = await api.importTmx(activeTm.id, f, conflictPolicy);
                          setMessage(
                            `TMX Imported: ${r.entries_imported} added, ${r.entries_updated} updated, ${r.duplicates_skipped} duplicates skipped.`
                          );
                          await loadTms();
                          await loadEntries();
                        } catch (err) {
                          setError(err instanceof Error ? err.message : "TMX import failed.");
                        }
                        e.target.value = "";
                      }}
                    />
                    <button
                      type="button"
                      data-testid="tm-export-tmx-btn"
                      className="btn btn-xs"
                      disabled={exportingTmx}
                      onClick={() => void handleExportTmx(activeTm.id)}
                    >
                      <Download size={12} /> Export TMX
                    </button>
                    {canDeleteResource && (
                      <button
                        type="button"
                        className="btn btn-danger btn-xs"
                        onClick={async () => {
                          await api.deleteTm(activeTm.id);
                          setSelectedTmId(null);
                          await loadTms();
                        }}
                      >
                        <Trash2 size={12} /> Delete
                      </button>
                    )}
                  </div>
                )}
              </div>

              <div className="card-body">
                {/* Add Manual Translation Unit (Managers only) */}
                {canManageResources && (
                  <form
                    onSubmit={async (e) => {
                      e.preventDefault();
                      if (!entrySrc.trim() || !entryTgt.trim()) return;
                      await api.addTmEntry(activeTm.id, {
                        source_text: entrySrc.trim(),
                        target_text: entryTgt.trim(),
                      });
                      setEntrySrc("");
                      setEntryTgt("");
                      await loadTms();
                      await loadEntries();
                    }}
                    style={{
                      display: "grid",
                      gridTemplateColumns: "1fr 1fr auto",
                      gap: 8,
                      marginBottom: 12,
                    }}
                  >
                    <input
                      className="input"
                      placeholder={`Source segment (${activeTm.source_locale})`}
                      value={entrySrc}
                      onChange={(e) => setEntrySrc(e.target.value)}
                      required
                    />
                    <input
                      className="input"
                      placeholder={`Target translation (${activeTm.target_locale})`}
                      value={entryTgt}
                      onChange={(e) => setEntryTgt(e.target.value)}
                      required
                    />
                    <button type="submit" className="btn btn-primary">
                      <Plus size={14} /> Add Unit
                    </button>
                  </form>
                )}

                <div style={{ position: "relative", marginBottom: 12 }}>
                  <Search size={13} style={{ position: "absolute", left: 9, top: 9, color: "var(--text-muted)" }} />
                  <input
                    className="input"
                    style={{ paddingLeft: 28 }}
                    placeholder="Search source or target text in TM…"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                  />
                </div>

                <div className="data-table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Source</th>
                        <th>Target</th>
                        <th>Status / Origin</th>
                        {canEditEntry && <th style={{ textAlign: "right" }}>Actions</th>}
                      </tr>
                    </thead>
                    <tbody>
                      {entries.map((entry) => (
                        <tr key={entry.id}>
                          <td>{entry.source_text}</td>
                          <td>{entry.target_text}</td>
                          <td>
                            <span className="badge badge-success">{entry.status}</span>{" "}
                            <span style={{ fontSize: 11, color: "var(--text-secondary)" }}>
                              {entry.origin} · {entry.usage_count}x
                            </span>
                          </td>
                          {canEditEntry && (
                            <td style={{ textAlign: "right" }}>
                              <button
                                type="button"
                                className="btn btn-danger btn-xs"
                                onClick={async () => {
                                  await api.deleteTmEntry(activeTm.id, entry.id);
                                  await loadTms();
                                  await loadEntries();
                                }}
                              >
                                <Trash2 size={11} />
                              </button>
                            </td>
                          )}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   DEDICATED TERMINOLOGY MANAGEMENT WORKSPACE (/resources/termbases — Area G)
   ═══════════════════════════════════════════════════════════════════════════ */

export const TermbaseManagementView: React.FC<{ currentRole: UserRole }> = ({
  currentRole,
}) => {
  const { searchParams } = useRouter();
  const [tbs, setTbs] = useState<TermbaseResource[]>([]);
  const [selectedTbId, setSelectedTbId] = useState<string | null>(
    () => searchParams.get("tbId")
  );
  const [concepts, setConcepts] = useState<TermConceptItem[]>([]);
  const [search, setSearch] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [exportingFormat, setExportingFormat] = useState<"tbx" | "csv" | null>(null);

  // Create Termbase
  const [tbName, setTbName] = useState("");
  const [tbDesc, setTbDesc] = useState("");

  // Add Concept
  const [domain, setDomain] = useState("legal");
  const [definition, setDefinition] = useState("");
  const [srcLocale, setSrcLocale] = useState("en-US");
  const [srcTerm, setSrcTerm] = useState("");
  const [tgtLocale, setTgtLocale] = useState("fa-AF");
  const [tgtTerm, setTgtTerm] = useState("");
  const [tgtStatus, setTgtStatus] = useState<"preferred" | "admitted" | "forbidden">(
    "preferred"
  );
  const importRef = useRef<HTMLInputElement | null>(null);

  const canManageResources = isOrgManagerRole(currentRole);
  const canDeleteResource = canManageResources;
  const canEditConcept = canManageResources;

  const loadTbs = useCallback(async () => {
    const res = await api.listTermbases();
    setTbs(res.items);
    if (!selectedTbId && res.items.length > 0) {
      setSelectedTbId(res.items[0].id);
    }
  }, [selectedTbId]);

  const loadConcepts = useCallback(async () => {
    if (!selectedTbId) {
      setConcepts([]);
      return;
    }
    const res = await api.listConcepts(selectedTbId);
    setConcepts(res.items);
  }, [selectedTbId]);

  useEffect(() => {
    void loadTbs();
  }, [loadTbs]);

  useEffect(() => {
    void loadConcepts();
  }, [loadConcepts]);

  const activeTb = tbs.find((x) => x.id === selectedTbId) || null;

  const handleExportTermbase = async (tbId: string, format: "tbx" | "csv") => {
    setExportingFormat(format);
    setError(null);
    try {
      const path =
        format === "tbx"
          ? `/api/v1/termbases/${tbId}/export-tbx`
          : `/api/v1/termbases/${tbId}/export-csv`;
      await downloadAuthenticatedFile(path, {
        fallbackFilename: `${tbId.slice(0, 8)}_glossary.${format}`,
        expectedExtension: `.${format}`,
      });
    } catch (err) {
      setError(
        err instanceof Error ? err.message : `${format.toUpperCase()} export failed.`
      );
    } finally {
      setExportingFormat(null);
    }
  };
  const filteredConcepts = concepts.filter((c) => {
    if (!search.trim()) return true;
    const q = search.trim().toLowerCase();
    return (
      c.domain.toLowerCase().includes(q) ||
      c.definition.toLowerCase().includes(q) ||
      c.terms.some((t) => t.term_text.toLowerCase().includes(q))
    );
  });

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1 className="page-title">Terminology & Glossaries</h1>
          <p className="page-subtitle">
            Concept-oriented terminology governance with Preferred, Admitted, and Forbidden QA enforcement plus ISO 30042 TBX & CSV interchange.
          </p>
        </div>
      </div>

      {message && <div className="banner banner-success">{message}</div>}
      {error && <div className="banner banner-error">{error}</div>}

      <div style={{ display: "grid", gridTemplateColumns: "320px minmax(0, 1fr)", gap: 16, alignItems: "start" }}>
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div className="card">
            <div className="card-header">
              <h2 className="card-title">Termbases ({tbs.length})</h2>
            </div>
            <div style={{ padding: 8, display: "flex", flexDirection: "column", gap: 4 }}>
              {tbs.map((tb) => (
                <button
                  key={tb.id}
                  type="button"
                  className="btn"
                  style={{
                    justifyContent: "space-between",
                    height: "auto",
                    padding: "8px 10px",
                    background: tb.id === selectedTbId ? "var(--blue-100)" : "var(--bg-surface)",
                    borderColor: tb.id === selectedTbId ? "var(--blue-600)" : "var(--border)",
                  }}
                  onClick={() => setSelectedTbId(tb.id)}
                >
                  <span style={{ fontWeight: 600 }}>{tb.name}</span>
                  <span className="badge">{tb.concept_count} concepts</span>
                </button>
              ))}
            </div>
          </div>

          {canManageResources && (
            <div className="card">
              <div className="card-header">
                <h2 className="card-title">Create Termbase</h2>
              </div>
              <form
                className="card-body"
                onSubmit={async (e) => {
                  e.preventDefault();
                  if (!tbName.trim()) return;
                  const created = await api.createTermbase({
                    name: tbName.trim(),
                    description: tbDesc.trim(),
                  });
                  setTbName("");
                  setTbDesc("");
                  setSelectedTbId(created.id);
                  await loadTbs();
                }}
              >
                <div style={{ marginBottom: 8 }}>
                  <label className="field-label">Termbase Name</label>
                  <input
                    className="input"
                    placeholder="e.g., Official Procurement Glossary"
                    value={tbName}
                    onChange={(e) => setTbName(e.target.value)}
                    required
                  />
                </div>
                <div style={{ marginBottom: 10 }}>
                  <label className="field-label">Description</label>
                  <input
                    className="input"
                    value={tbDesc}
                    onChange={(e) => setTbDesc(e.target.value)}
                  />
                </div>
                <button type="submit" className="btn btn-primary" style={{ width: "100%" }}>
                  <Plus size={14} /> Create Termbase
                </button>
              </form>
            </div>
          )}
        </div>

        <div className="card">
          {!activeTb ? (
            <div className="card-body" style={{ color: "var(--text-secondary)" }}>
              {canManageResources
                ? "Select or create a Termbase on the left to manage terminology concepts."
                : "Select an assigned project Termbase on the left to inspect terminology concepts."}
            </div>
          ) : (
            <>
              <div className="card-header">
                <div>
                  <h2 className="card-title" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <BookOpen size={15} /> {activeTb.name}
                  </h2>
                </div>
                {canManageResources && (
                  <div style={{ display: "flex", gap: 6 }}>
                    <button
                      type="button"
                      className="btn btn-xs"
                      onClick={() => importRef.current?.click()}
                    >
                      <Upload size={12} /> Import TBX / CSV
                    </button>
                    <input
                      ref={importRef}
                      type="file"
                      accept=".tbx,.csv,.xml"
                      style={{ display: "none" }}
                      onChange={async (e) => {
                        const f = e.target.files?.[0];
                        if (!f) return;
                        try {
                          const r = await api.importGlossary(activeTb.id, f, srcLocale, tgtLocale);
                          setError(null);
                          setMessage(
                            `Imported ${r.concepts_imported} concepts (${r.terms_imported} terms).`
                          );
                          await loadTbs();
                          await loadConcepts();
                        } catch (err) {
                          setError(
                            err instanceof Error ? err.message : "Glossary import failed."
                          );
                        }
                        e.target.value = "";
                      }}
                    />
                    <button
                      type="button"
                      data-testid="tb-export-tbx-btn"
                      className="btn btn-xs"
                      disabled={exportingFormat === "tbx"}
                      onClick={() => void handleExportTermbase(activeTb.id, "tbx")}
                    >
                      <Download size={12} /> Export TBX
                    </button>
                    <button
                      type="button"
                      data-testid="tb-export-csv-btn"
                      className="btn btn-xs"
                      disabled={exportingFormat === "csv"}
                      onClick={() => void handleExportTermbase(activeTb.id, "csv")}
                    >
                      <Download size={12} /> Export CSV
                    </button>
                    {canDeleteResource && (
                      <button
                        type="button"
                        className="btn btn-danger btn-xs"
                        onClick={async () => {
                          await api.deleteTermbase(activeTb.id);
                          setSelectedTbId(null);
                          await loadTbs();
                        }}
                      >
                        <Trash2 size={12} />
                      </button>
                    )}
                  </div>
                )}
              </div>

              <div className="card-body">
                {canManageResources && (
                  <form
                    onSubmit={async (e) => {
                      e.preventDefault();
                      if (!srcTerm.trim() || !tgtTerm.trim()) return;
                      await api.addConcept(activeTb.id, {
                        domain,
                        definition,
                        terms: [
                          { locale: srcLocale, term_text: srcTerm.trim(), status: "preferred" },
                          { locale: tgtLocale, term_text: tgtTerm.trim(), status: tgtStatus },
                        ],
                      });
                      setSrcTerm("");
                      setTgtTerm("");
                      setDefinition("");
                      await loadTbs();
                      await loadConcepts();
                    }}
                    style={{
                      padding: 12,
                      background: "var(--bg-subtle)",
                      borderRadius: 6,
                      border: "1px solid var(--border)",
                      marginBottom: 14,
                    }}
                  >
                    <div style={{ display: "grid", gridTemplateColumns: "95px 1fr 95px 1fr 125px auto", gap: 6, marginBottom: 8 }}>
                      <input
                        className="input"
                        value={srcLocale}
                        onChange={(e) => setSrcLocale(e.target.value)}
                      />
                      <input
                        className="input"
                        placeholder="Source term"
                        value={srcTerm}
                        onChange={(e) => setSrcTerm(e.target.value)}
                        required
                      />
                      <input
                        className="input"
                        value={tgtLocale}
                        onChange={(e) => setTgtLocale(e.target.value)}
                      />
                      <input
                        className="input"
                        placeholder="Target term"
                        value={tgtTerm}
                        onChange={(e) => setTgtTerm(e.target.value)}
                        required
                      />
                      <select
                        className="select"
                        value={tgtStatus}
                        onChange={(e) =>
                          setTgtStatus(e.target.value as "preferred" | "admitted" | "forbidden")
                        }
                      >
                        <option value="preferred">Preferred</option>
                        <option value="admitted">Admitted</option>
                        <option value="forbidden">Forbidden</option>
                      </select>
                      <button type="submit" className="btn btn-primary">
                        Add Concept
                      </button>
                    </div>
                    <div style={{ display: "grid", gridTemplateColumns: "160px 1fr", gap: 6 }}>
                      <input
                        className="input"
                        placeholder="Domain"
                        value={domain}
                        onChange={(e) => setDomain(e.target.value)}
                      />
                      <input
                        className="input"
                        placeholder="Concept definition / usage note (optional)"
                        value={definition}
                        onChange={(e) => setDefinition(e.target.value)}
                      />
                    </div>
                  </form>
                )}

                <input
                  className="input"
                  style={{ marginBottom: 12 }}
                  placeholder="Filter concepts by term, domain, or definition…"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />

                <div className="data-table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Domain</th>
                        <th>Concept Terms</th>
                        <th>Definition</th>
                        {canEditConcept && <th style={{ textAlign: "right" }}>Delete</th>}
                      </tr>
                    </thead>
                    <tbody>
                      {filteredConcepts.map((c) => (
                        <tr key={c.id}>
                          <td>
                            <span className="badge">{c.domain || "general"}</span>
                          </td>
                          <td>
                            {c.terms.map((t) => (
                              <span key={t.id} style={{ marginRight: 10 }}>
                                <strong>{t.term_text}</strong>{" "}
                                <span
                                  className={
                                    t.status === "forbidden"
                                      ? "badge badge-danger"
                                      : "badge badge-success"
                                  }
                                >
                                  {t.locale} · {t.status}
                                </span>
                              </span>
                            ))}
                          </td>
                          <td style={{ color: "var(--text-secondary)" }}>
                            {c.definition || "—"}
                          </td>
                          {canEditConcept && (
                            <td style={{ textAlign: "right" }}>
                              <button
                                type="button"
                                className="btn btn-danger btn-xs"
                                onClick={async () => {
                                  await api.deleteConcept(activeTb.id, c.id);
                                  await loadTbs();
                                  await loadConcepts();
                                }}
                              >
                                <Trash2 size={11} />
                              </button>
                            </td>
                          )}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
};
