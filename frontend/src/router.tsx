import React, { createContext, useCallback, useContext, useEffect, useState } from "react";

export interface RouteState {
  pathname: string;
  search: string;
  searchParams: URLSearchParams;
}

interface RouterContextValue extends RouteState {
  navigate: (to: string, options?: { replace?: boolean }) => void;
}

function readLocation(): RouteState {
  const pathname = window.location.pathname || "/dashboard";
  const search = window.location.search || "";
  return {
    pathname: pathname === "/" ? "/dashboard" : pathname,
    search,
    searchParams: new URLSearchParams(search),
  };
}

const RouterContext = createContext<RouterContextValue>({
  pathname: "/dashboard",
  search: "",
  searchParams: new URLSearchParams(),
  navigate: () => undefined,
});

export function RouterProvider({ children }: { children: React.ReactNode }) {
  const [loc, setLoc] = useState<RouteState>(() => readLocation());

  useEffect(() => {
    const onPopState = () => setLoc(readLocation());
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const navigate = useCallback((to: string, options?: { replace?: boolean }) => {
    const target = to.startsWith("/") ? to : `/${to}`;
    if (options?.replace) {
      window.history.replaceState(null, "", target);
    } else {
      window.history.pushState(null, "", target);
    }
    setLoc(readLocation());
  }, []);

  return (
    <RouterContext.Provider value={{ ...loc, navigate }}>
      {children}
    </RouterContext.Provider>
  );
}

export function useRouter(): RouterContextValue {
  return useContext(RouterContext);
}

export function matchPath(
  pattern: string,
  pathname: string
): Record<string, string> | null {
  const patParts = pattern.split("/").filter(Boolean);
  const pathParts = pathname.split("/").filter(Boolean);
  if (patParts.length !== pathParts.length) return null;
  const params: Record<string, string> = {};
  for (let i = 0; i < patParts.length; i += 1) {
    const pp = patParts[i];
    const actual = pathParts[i];
    if (pp.startsWith(":")) {
      params[pp.slice(1)] = decodeURIComponent(actual);
    } else if (pp !== actual) {
      return null;
    }
  }
  return params;
}
