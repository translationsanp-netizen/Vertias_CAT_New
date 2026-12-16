import React, { useCallback, useEffect, useId, useRef, useState } from "react";
import { ChevronDown, Menu, X } from "lucide-react";
import {
  FOOTER_COLUMNS,
  PRIMARY_NAV,
  SIGN_IN_LABEL,
  SIGN_IN_PATH,
  SITE_TAGLINE,
  isPublicNamespacePath,
} from "./content";

/**
 * Public navigation and footer.
 *
 * Two accessibility decisions worth naming, because they are the ones usually skipped:
 *
 * 1. The desktop dropdown is a real disclosure: the trigger is a `<button>` with `aria-expanded` and
 *    `aria-controls`, it opens on click *and* on keyboard activation, closes on Escape, and closes when focus leaves
 *    the group. A hover-only menu is unusable by keyboard and unusable on touch.
 * 2. The mobile menu traps nothing and hides its links when closed via `hidden` on the container rather than
 *    `display:none` alone plus `aria-hidden`, so the tab order and the accessibility tree agree with what is drawn.
 */

const isActive = (pathname: string, to: string): boolean => {
  // `/home` is the site's front page, so it is only "current" on itself; a prefix match here would mark it active on
  // nothing else, but the explicit case documents that the root is not the website's home.
  // `/` and `/home` are the same page, so the brand link and any home-relative
  // active state must not flicker between them.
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

/**
 * A real anchor. Client-side navigation is an enhancement on top of a working href, which is what makes direct
 * loading, middle-click, open-in-new-tab and crawlers all behave.
 */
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
    // Fragment links and application routes retain native navigation: fragments work without JS,
    // while /login must load the authenticated root rather than the public site's 404.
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
  <PublicLink to="/" onNavigate={onNavigate} className="vc-brand" testId="public-brand">
    <img
      src="/brand/veritascat-logo-nav.png"
      alt={`VeritasCAT — ${SITE_TAGLINE}`}
      className="vc-brand__logo"
      width={186}
      height={40}
    />
  </PublicLink>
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

  // A route change always closes the menus. Without this a navigation that does not remount the header (same-page
  // anchor) leaves the panel open over the new content.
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
    <header className="vc-header" data-testid="public-header">
      <div className="vc-container vc-header__inner">
        <Brand onNavigate={navigate} />

        <nav className="vc-nav" aria-label="Primary">
          {PRIMARY_NAV.map((item) => {
            if (!item.children) {
              return (
                <PublicLink
                  key={item.to}
                  to={item.to}
                  onNavigate={navigate}
                  className={`vc-nav__link${isActive(pathname, item.to) ? " vc-nav__link--active" : ""}`}
                  testId={`nav-${item.label.toLowerCase()}`}
                  aria-current={isActive(pathname, item.to) ? "page" : undefined}
                >
                  {item.label}
                </PublicLink>
              );
            }
            const open = openGroup === item.label;
            const menuId = `nav-menu-${item.label.toLowerCase()}`;
            return (
              <div
                key={item.label}
                className={`vc-nav__item${open ? " vc-nav__item--open" : ""}${(item.children?.length ?? 0) > 5 ? " vc-nav__item--wide" : ""}`}
                ref={(el) => {
                  groupRefs.current[item.label] = el;
                }}
                onBlur={(event) => {
                  if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOpenGroup(null);
                }}
              >
                <button
                  type="button"
                  className="vc-nav__trigger"
                  aria-expanded={open}
                  aria-controls={menuId}
                  aria-haspopup="true"
                  onClick={() => setOpenGroup(open ? null : item.label)}
                  data-testid={`nav-group-${item.label.toLowerCase()}`}
                >
                  {item.label}
                  <ChevronDown size={14} aria-hidden="true" />
                </button>
                {open && (
                  <div className={`vc-nav__menu${item.label === "Platform" ? " vc-nav__menu--product" : ""}`} id={menuId}>
                    <div className="vc-nav__menu-list">
                      {item.children.map((child) => (
                        <PublicLink
                          key={`${child.label}-${child.to}`}
                          to={child.to}
                          onNavigate={navigate}
                          className="vc-nav__menu-item"
                        >
                          <span className="vc-nav__menu-label">{child.label}</span>
                          {child.description && (
                            <span className="vc-nav__menu-desc">{child.description}</span>
                          )}
                        </PublicLink>
                      ))}
                    </div>
                    {item.label === "Platform" ? (
                      <div className="vc-nav__feature">
                        <span className="vc-nav__feature-kicker">Product record</span>
                        <strong>From source document to signed handover.</strong>
                        <p>One environment for the work, the decisions and the package the client receives.</p>
                        <PublicLink to="/" onNavigate={navigate} className="vc-nav__feature-link">
                          See the product tour <span aria-hidden="true">→</span>
                        </PublicLink>
                        <PublicLink to="/verify" onNavigate={navigate} className="vc-nav__feature-link">
                          How delivery is verified <span aria-hidden="true">→</span>
                        </PublicLink>
                      </div>
                    ) : null}
                  </div>
                )}
              </div>
            );
          })}
        </nav>

        <div className="vc-header__actions">
          <PublicLink to="/pricing" onNavigate={navigate} className="vc-header__utility" testId="nav-pricing">
            Pricing
          </PublicLink>
          <PublicLink
            to={SIGN_IN_PATH}
            onNavigate={onNavigate}
            className="vc-btn vc-btn--secondary vc-btn--sm"
            testId="header-sign-in"
          >
            {SIGN_IN_LABEL}
          </PublicLink>
          <PublicLink to="/contact" onNavigate={navigate} className="vc-btn vc-btn--primary vc-btn--sm vc-btn--mobile-keep">
            Talk to TMU
          </PublicLink>
          {/* The public site is served in English only. A language menu would be a
              control with nothing behind it, so the header states the fact and
              points to what actually exists: the languages we work in. */}
          <a href="/#language" className="vc-header__lang" aria-label="EN — English. See the languages VeritasCAT works in.">
            <span className="vc-header__lang-globe" aria-hidden="true">◍</span>
            <span className="vc-header__lang-code">EN</span>
          </a>
          <button
            type="button"
            className="vc-mobile-toggle"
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
        className={`vc-mobile-nav${mobileOpen ? " vc-mobile-nav--open" : ""}`}
        data-testid="mobile-menu"
        hidden={!mobileOpen}
        onClick={(event) => {
          if ((event.target as HTMLElement).closest('a[href*="#"]')) closeAll();
        }}
      >
        <div className="vc-container">
          {PRIMARY_NAV.map((item) => (
            <div key={item.label} className="vc-mobile-nav__group">
              <PublicLink
                to={item.to}
                onNavigate={navigate}
                className="vc-mobile-nav__link"
                testId={`mobile-nav-${item.label.toLowerCase()}`}
              >
                {item.label}
              </PublicLink>
              {item.children && (
                <div className="vc-mobile-nav__sub">
                  {item.children.map((child) => (
                    <PublicLink
                      key={`${child.label}-${child.to}`}
                      to={child.to}
                      onNavigate={navigate}
                      className="vc-mobile-nav__sublink"
                    >
                      {child.label}
                    </PublicLink>
                  ))}
                </div>
              )}
            </div>
          ))}
          <div className="vc-mobile-nav__actions">
            <PublicLink to="/platform" onNavigate={navigate} className="vc-btn vc-btn--primary">
              Explore platform
            </PublicLink>
            <PublicLink to="/contact" onNavigate={navigate} className="vc-btn vc-btn--secondary">Talk to TMU</PublicLink>
            <PublicLink to="/pricing" onNavigate={navigate} className="vc-btn vc-btn--secondary">Pricing approach</PublicLink>
            <PublicLink to={SIGN_IN_PATH} onNavigate={onNavigate} className="vc-btn vc-btn--secondary">
              {SIGN_IN_LABEL}
            </PublicLink>
          </div>
          {/* The header hides "Pricing" and the language marker below the
              navigation breakpoint. Without these two lines the mobile menu would
              be the only primary navigation that cannot reach /pricing at all. */}
          <div className="vc-mobile-nav__meta">
            <a href="/#language" aria-label="EN — English. See the languages VeritasCAT works in.">EN · English</a>
          </div>
        </div>
      </div>
      <noscript><style>{`.vc-public .vc-nav, .vc-public .vc-mobile-toggle { display: none !important; }`}</style><nav className="p31-nojs-nav vc-container" aria-label="Primary navigation without JavaScript">
        <a href="/platform">Platform</a><a href="/solutions">Solutions</a><a href="/services">Services</a><a href="/library">Resources</a><a href="/about">Company</a><a href="/pricing">Pricing</a><a href="/login">Sign in</a>
      </nav></noscript>
    </header>
  );
};

export const PublicFooter: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => {
  const year = new Date().getFullYear();
  return (
    <footer className="vc-footer" data-testid="public-footer">
      <div className="vc-container">
        <div className="vc-footer__top">
          <div>
            <img
              src="/brand/veritascat-logo-transparent.png"
              alt={`VeritasCAT — ${SITE_TAGLINE}`}
              className="vc-footer__logo"
              width={158}
              height={34}
              loading="lazy"
              decoding="async"
              style={{ filter: "brightness(0) invert(1)" }}
            />
            <p className="vc-footer__brand-text">
              Translation technology by the Translation Management Unit of Afghan Notary Public, alongside TMU-managed professional services.
            </p>
          </div>
          {FOOTER_COLUMNS.map((column) => (
            <nav key={column.title} aria-label={column.title}>
              <div className="vc-footer__col-title">{column.title}</div>
              <div className="vc-footer__links">
                {column.items.map((link) => (
                  <PublicLink
                    key={link.to}
                    to={link.to}
                    onNavigate={onNavigate}
                    className="vc-footer__link"
                  >
                    {link.label}
                  </PublicLink>
                ))}
              </div>
            </nav>
          ))}
        </div>
        <div className="vc-footer__bottom">
          <span>© {year} VeritasCAT. All rights reserved.</span>
          <span className="vc-footer__status" data-testid="footer-pre-launch-status">
            Pre-launch public website
          </span>
        </div>
      </div>
    </footer>
  );
};

/* ── Layout primitives ─────────────────────────────────────────────────────── */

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
  ]
    .filter(Boolean)
    .join(" ");
  return (
    // `data-surface` is what the stylesheet keys light-on-dark text off. It is declared here, once, so a navy
    // section cannot be added without the text rules that make its contents readable.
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
  <nav className="vc-breadcrumbs" aria-label="Breadcrumb" data-testid="breadcrumbs">
    {trail.map((crumb, index) => (
      <React.Fragment key={`${crumb.label}-${index}`}>
        {index > 0 && <span aria-hidden="true">/</span>}
        {crumb.to ? (
          <PublicLink to={crumb.to} onNavigate={onNavigate}>
            {crumb.label}
          </PublicLink>
        ) : (
          <span aria-current="page">{crumb.label}</span>
        )}
      </React.Fragment>
    ))}
  </nav>
);
