import React, { useCallback, useEffect, useId, useRef, useState } from "react";
import { Menu, X } from "lucide-react";
import {
  FOOTER_COLUMNS,
  PRIMARY_NAV,
  SIGN_IN_LABEL,
  SIGN_IN_PATH,
  SITE_TAGLINE,
  isPublicNamespacePath,
} from "./content";

/**
 * Phase 41 public navigation and footer.
 *
 * The navigation is the site's product catalogue: eight top-level destinations, large mega
 * panels with grouped links, and a floating white capsule over the page field. The underlying
 * interaction rules from Phase 36–40 are preserved: real anchors, disclosure buttons with
 * aria-expanded/aria-controls, Escape and outside-click close, and a mobile menu that is removed
 * from the tab order when closed.
 */

const isActive = (pathname: string, to: string): boolean => {
  if (to === "/home" || to === "/") return pathname === "/" || pathname === "/home";
  return pathname === to || pathname.startsWith(`${to}/`);
};

interface LinkProps {
  to: string;
  onNavigate: (to: string) => void;
  children: React.ReactNode;
  className?: string;
  testId?: string;
  "aria-current"?: "page" | undefined;
}

/** A real anchor, enhanced with client-side navigation. */
export const PublicLink: React.FC<LinkProps> = ({
  to,
  onNavigate,
  children,
  className,
  testId,
  ...rest
}) => {
  const handleClick = (event: React.MouseEvent<HTMLAnchorElement>) => {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      return;
    }
    if (to.includes("#") || !isPublicNamespacePath(to)) return;
    event.preventDefault();
    onNavigate(to);
  };

  return (
    <a
      href={to}
      className={className}
      onClick={handleClick}
      data-testid={testId}
      aria-current={rest["aria-current"]}
    >
      {children}
    </a>
  );
};

const Brand: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <PublicLink to="/" onNavigate={onNavigate} className="p41-brand" testId="public-brand">
    <img
      src="/brand/veritascat-logo-nav.png"
      alt={`VeritasCAT — ${SITE_TAGLINE}`}
      className="p41-brand__logo"
      width={186}
      height={40}
    />
  </PublicLink>
);

const groupChildren = (children: NonNullable<(typeof PRIMARY_NAV)[number]["children"]>) => {
  const groups = new Map<string, typeof children>();
  for (const child of children) {
    const key = child.group ?? "";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(child);
  }
  return Array.from(groups.entries());
};

const Arrow = () => (
  <svg width="13" height="13" viewBox="0 0 16 16" aria-hidden="true">
    <path d="M2.5 8h11M9 3.5 13.5 8 9 12.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

interface HeaderProps {
  pathname: string;
  onNavigate: (to: string) => void;
}

export const PublicHeader: React.FC<HeaderProps> = ({ pathname, onNavigate }) => {
  const [openGroup, setOpenGroup] = useState<string | null>(null);
  const [mobileOpen, setMobileOpen] = useState(false);
  const groupRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const mobileId = useId();
  const mobileToggleRef = useRef<HTMLButtonElement>(null);

  const closeAll = useCallback(() => {
    setOpenGroup(null);
    setMobileOpen(false);
  }, []);

  useEffect(() => {
    closeAll();
  }, [pathname, closeAll]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        if (mobileOpen) mobileToggleRef.current?.focus();
        else if (openGroup) groupRefs.current[openGroup]?.querySelector("button")?.focus();
        closeAll();
      }
    };
    const onPointerDown = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (!target) return;
      const inside = Object.values(groupRefs.current).some((el) => el?.contains(target));
      if (!inside) setOpenGroup(null);
    };
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("mousedown", onPointerDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("mousedown", onPointerDown);
    };
  }, [closeAll, mobileOpen, openGroup]);

  const navigate = (to: string) => {
    closeAll();
    onNavigate(to);
  };

  return (
    <header className="p41-header" data-testid="public-header">
      <div className="p41-header__shell">
        <div className="p41-header__bar">
          <Brand onNavigate={navigate} />
          <nav className="p41-nav" aria-label="Primary">
            {PRIMARY_NAV.map((item) => {
              if (!item.children) {
                return (
                  <PublicLink
                    key={item.label}
                    to={item.to}
                    onNavigate={navigate}
                    className={`p41-nav__link${isActive(pathname, item.to) ? " is-active" : ""}`}
                    testId={`nav-${item.label.toLowerCase()}`}
                    aria-current={isActive(pathname, item.to) ? "page" : undefined}
                  >
                    {item.label}
                  </PublicLink>
                );
              }
              const open = openGroup === item.label;
              const menuId = `nav-menu-${item.label.toLowerCase()}`;
              const grouped = groupChildren(item.children);
              const isGrouped = grouped.some(([group]) => group);
              return (
                <div
                  key={item.label}
                  className={`p41-nav__item${open ? " is-open" : ""}`}
                  ref={(el) => { groupRefs.current[item.label] = el; }}
                  onBlur={(event) => {
                    if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOpenGroup(null);
                  }}
                >
                  <button
                    type="button"
                    className={`p41-nav__trigger${isActive(pathname, item.to) ? " is-active" : ""}`}
                    aria-expanded={open}
                    aria-controls={menuId}
                    aria-haspopup="true"
                    onClick={() => setOpenGroup(open ? null : item.label)}
                    data-testid={`nav-group-${item.label.toLowerCase()}`}
                  >
                    {item.label}
                    <svg width="11" height="11" viewBox="0 0 12 12" aria-hidden="true" className="p41-nav__chevron">
                      <path d="m2.5 4.5 3.5 3 3.5-3" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                  </button>
                  {open && (
                    <div className={`p41-mega${isGrouped ? " p41-mega--grouped" : ""}`} id={menuId}>
                      <div className="p41-mega__inner">
                        {isGrouped ? (
                          <div className="p41-mega__columns">
                            {grouped.map(([group, children]) => (
                              <div className="p41-mega__column" key={group || "all"}>
                                {group ? <p className="p41-mega__label">{group}</p> : null}
                                {children.map((child) => (
                                  <PublicLink
                                    key={`${child.label}-${child.to}`}
                                    to={child.to}
                                    onNavigate={navigate}
                                    className="p41-mega__link"
                                  >
                                    <span>{child.label}</span>
                                    {child.description ? <small>{child.description}</small> : null}
                                  </PublicLink>
                                ))}
                              </div>
                            ))}
                          </div>
                        ) : (
                          <div className="p41-mega__flat">
                            {item.children.map((child) => (
                              <PublicLink
                                key={`${child.label}-${child.to}`}
                                to={child.to}
                                onNavigate={navigate}
                                className="p41-mega__link"
                              >
                                <span>{child.label}</span>
                                {child.description ? <small>{child.description}</small> : null}
                              </PublicLink>
                            ))}
                          </div>
                        )}
                        {item.label === "Platform" ? (
                          <aside className="p41-mega__feature">
                            <span className="p41-mega__feature-kicker">The record</span>
                            <strong>From source document to signed handover.</strong>
                            <p>One environment for the work, the decisions and the package the client receives.</p>
                            <PublicLink to="/product-tour" onNavigate={navigate} className="p41-mega__feature-link">
                              Product tour <Arrow />
                            </PublicLink>
                            <PublicLink to="/verify" onNavigate={navigate} className="p41-mega__feature-link">
                              How delivery is verified <Arrow />
                            </PublicLink>
                            <span className="p41-mega__feature-meta">24 formats · 5 report families · 6 roles</span>
                          </aside>
                        ) : null}
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </nav>

          <div className="p41-actions">
            <PublicLink to={SIGN_IN_PATH} onNavigate={onNavigate} className="p41-actions__signin" testId="header-sign-in">
              {SIGN_IN_LABEL}
            </PublicLink>
            <PublicLink to="/platform" onNavigate={navigate} className="p41-actions__cta">
              Explore platform <Arrow />
            </PublicLink>
            <a href="/#language" className="p41-actions__lang" aria-label="EN — English. See the languages VeritasCAT works in.">
              <span aria-hidden="true">◍</span> EN
            </a>
            <button
              type="button"
              className="p41-mobile-toggle"
              ref={mobileToggleRef}
              aria-expanded={mobileOpen}
              aria-controls={mobileId}
              aria-label={mobileOpen ? "Close menu" : "Open menu"}
              onClick={() => setMobileOpen((v) => !v)}
              data-testid="mobile-menu-toggle"
            >
              {mobileOpen ? <X size={20} aria-hidden="true" /> : <Menu size={20} aria-hidden="true" />}
            </button>
          </div>
        </div>

        <div
          id={mobileId}
          className={`p41-mobile-nav${mobileOpen ? " is-open" : ""}`}
          data-testid="mobile-menu"
          hidden={!mobileOpen}
        >
          <div className="p41-mobile-nav__head">
            <span>Menu</span>
            <PublicLink to={SIGN_IN_PATH} onNavigate={onNavigate} className="p41-mobile-nav__signin">
              {SIGN_IN_LABEL}
            </PublicLink>
          </div>
          {PRIMARY_NAV.map((item) => (
            <div className="p41-mobile-nav__group" key={item.label}>
              <PublicLink
                to={item.to}
                onNavigate={navigate}
                className="p41-mobile-nav__link"
                testId={`mobile-nav-${item.label.toLowerCase()}`}
              >
                {item.label}
              </PublicLink>
              {item.children ? (
                <div className="p41-mobile-nav__sub">
                  {item.children.map((child) => (
                    <PublicLink key={`${child.label}-${child.to}`} to={child.to} onNavigate={navigate}>
                      {child.label}
                    </PublicLink>
                  ))}
                </div>
              ) : null}
            </div>
          ))}
          <div className="p41-mobile-nav__actions">
            <PublicLink to="/platform" onNavigate={navigate} className="p41-mobile-nav__cta">
              Explore platform <Arrow />
            </PublicLink>
            <a href="/#language" className="p41-mobile-nav__lang">EN · English</a>
          </div>
        </div>
      </div>
      <noscript>
        <style>{`.p41-nav, .p41-mobile-toggle { display: none !important; }`}</style>
        <nav className="p41-nojs" aria-label="Primary navigation without JavaScript">
          <p className="vc-visually-hidden">Primary navigation without JavaScript</p>
          <a href="/platform">Platform</a><a href="/solutions">Solutions</a><a href="/services">Services</a><a href="/security">Trust</a><a href="/library">Resources</a><a href="/pricing">Pricing</a><a href="/about">Company</a><a href="/login">Sign in</a>
        </nav>
      </noscript>
    </header>
  );
};

export const PublicFooter: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => {
  const year = new Date().getFullYear();
  return (
    <footer className="p41-footer" data-testid="public-footer">
      <div className="p41-footer__shell">
        <div className="p41-footer__top">
          <div className="p41-footer__brand">
            <img
              src="/brand/veritascat-logo-transparent.png"
              alt={`VeritasCAT — ${SITE_TAGLINE}`}
              width={158}
              height={34}
              loading="lazy"
              decoding="async"
            />
            <p>
              Translation technology by the Translation Management Unit of Afghan Notary Public,
              alongside TMU-managed professional services.
            </p>
            <span className="p41-footer__institution">TMU · ANP</span>
          </div>
          {FOOTER_COLUMNS.map((column) => (
            <nav key={column.title} aria-label={column.title} className="p41-footer__col">
              <div className="p41-footer__col-title">{column.title}</div>
              {column.items.map((link) => (
                <PublicLink key={link.to} to={link.to} onNavigate={onNavigate} className="p41-footer__link">
                  {link.label}
                </PublicLink>
              ))}
            </nav>
          ))}
        </div>
        <div className="p41-footer__bottom">
          <span>© {year} VeritasCAT. All rights reserved.</span>
          <span className="p41-footer__legal">
            <PublicLink to="/legal/privacy" onNavigate={onNavigate}>Privacy</PublicLink>
            <PublicLink to="/legal/terms" onNavigate={onNavigate}>Terms</PublicLink>
            <PublicLink to="/security" onNavigate={onNavigate}>Security</PublicLink>
            <PublicLink to="/verify" onNavigate={onNavigate}>Verification</PublicLink>
          </span>
          <span className="p41-footer__status" data-testid="footer-pre-launch-status">Pre-launch public website</span>
        </div>
      </div>
    </footer>
  );
};

/* ── Layout primitives used by legacy pages ──────────────────────────────── */

export const Section: React.FC<{
  children: React.ReactNode;
  variant?: "default" | "subtle" | "navy";
  tight?: boolean;
  id?: string;
  className?: string;
}> = ({ children, variant = "default", tight, id, className }) => {
  const classes = [
    "vc-section",
    tight ? "vc-section--tight" : "",
    variant === "subtle" ? "vc-section--subtle" : "",
    variant === "navy" ? "vc-section--navy" : "",
    className ?? "",
  ].filter(Boolean).join(" ");
  return (
    <section className={classes} id={id} data-surface={variant === "navy" ? "dark" : undefined}>
      <div className="vc-container">{children}</div>
    </section>
  );
};

export const SectionHead: React.FC<{
  eyebrow?: string;
  title: string;
  lede?: string;
  as?: "h1" | "h2";
}> = ({ eyebrow, title, lede, as = "h2" }) => {
  const Heading = as;
  return (
    <div className="vc-section-head">
      {eyebrow && <span className="vc-eyebrow">{eyebrow}</span>}
      <Heading className={as === "h1" ? "vc-heading-xl" : "vc-heading-lg"}>{title}</Heading>
      {lede && <p className="vc-lede" style={{ marginTop: 18 }}>{lede}</p>}
    </div>
  );
};

export const Breadcrumbs: React.FC<{
  trail: Array<{ label: string; to?: string }>;
  onNavigate: (to: string) => void;
}> = ({ trail, onNavigate }) => (
  <nav className="p41-breadcrumbs" aria-label="Breadcrumb" data-testid="breadcrumbs">
    {trail.map((crumb, index) => (
      <React.Fragment key={`${crumb.label}-${index}`}>
        {index > 0 && <span aria-hidden="true">/</span>}
        {crumb.to ? (
          <PublicLink to={crumb.to} onNavigate={onNavigate}>{crumb.label}</PublicLink>
        ) : (
          <span aria-current="page">{crumb.label}</span>
        )}
      </React.Fragment>
    ))}
  </nav>
);
