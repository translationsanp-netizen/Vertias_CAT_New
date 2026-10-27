import React, { useCallback, useEffect, useState } from "react";
import { catApi, setActiveActorId } from "./api/client";
import { CatEditorView } from "./components/CatEditorView";
import { ProjectWorkspaceView } from "./components/ProjectWorkspaceView";
import type { ActorSummary, DocumentSummary, ProjectDetail, ProjectSummary } from "./types/cat";

export const App: React.FC = () => {
  const [actors, setActors] = useState<ActorSummary[]>([]);
  const [currentActorId, setCurrentActorId] = useState<string>("");
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [selectedProject, setSelectedProject] = useState<ProjectDetail | null>(null);
  const [activeDocument, setActiveDocument] = useState<DocumentSummary | null>(null);
  const [healthStatus, setHealthStatus] = useState<string>("checking…");

  const refreshProjects = useCallback(async () => {
    const list = await catApi.listProjects();
    setProjects(list);
  }, []);

  const selectProject = useCallback(async (projectId: string) => {
    const detail = await catApi.getProject(projectId);
    setSelectedProject(detail);
  }, []);

  useEffect(() => {
    void (async () => {
      try {
        const [health, actorList, projectList] = await Promise.all([
          catApi.getHealth(),
          catApi.listActors(),
          catApi.listProjects(),
        ]);
        setHealthStatus(`${health.status} (${health.database_dialect})`);
        setActors(actorList);
        if (actorList.length > 0) {
          const defaultTranslator =
            actorList.find((a) => a.role === "translator") || actorList[0];
          setCurrentActorId(defaultTranslator.id);
          setActiveActorId(defaultTranslator.id);
        }
        setProjects(projectList);
        if (projectList.length > 0) {
          const detail = await catApi.getProject(projectList[0].id);
          setSelectedProject(detail);
        }
      } catch {
        setHealthStatus("offline");
      }
    })();
  }, []);

  const handleActorChange = (actorId: string) => {
    setCurrentActorId(actorId);
    setActiveActorId(actorId);
  };

  return (
    <div>
      <header className="app-header">
        <div className="brand-group">
          <span className="brand-title">TMU CAT Studio</span>
          <span className="brand-badge">Standalone Edition • OOXML Fidelity Engine</span>
        </div>

        <div className="header-controls">
          <span style={{ fontSize: "0.75rem", color: "#94a3b8" }}>
            API: <strong>{healthStatus}</strong>
          </span>
          {actors.length > 0 && (
            <label style={{ display: "flex", alignItems: "center", gap: "0.35rem", fontSize: "0.78rem" }}>
              <span>Role:</span>
              <select
                className="actor-select"
                value={currentActorId}
                onChange={(e) => handleActorChange(e.target.value)}
                aria-label="Active workspace actor"
              >
                {actors.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.display_name} ({a.role})
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
      </header>

      {activeDocument && selectedProject ? (
        <CatEditorView
          project={selectedProject}
          documentSummary={activeDocument}
          onBackToProject={() => {
            setActiveDocument(null);
            void selectProject(selectedProject.id);
          }}
        />
      ) : (
        <ProjectWorkspaceView
          projects={projects}
          selectedProject={selectedProject}
          onRefreshProjects={refreshProjects}
          onSelectProject={selectProject}
          onOpenDocument={(doc) => setActiveDocument(doc)}
        />
      )}
    </div>
  );
};
