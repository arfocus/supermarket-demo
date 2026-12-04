// Inline SVG icons. Robot silhouettes are decorative and follow currentColor.

import type { RobotKind } from "../lib/types";

type P = { className?: string };

/** Quadruped silhouette: low body, sensor head, four articulated legs. */
export function QuadrupedIcon({ className }: P) {
  return (
    <svg className={className} viewBox="0 0 64 44" fill="none" stroke="currentColor" strokeWidth="2.4"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="14" y="14" width="30" height="12" rx="4" fill="currentColor" fillOpacity="0.18" />
      <path d="M44 16 L54 12 L54 22 L44 24 Z" fill="currentColor" fillOpacity="0.28" stroke="none" />
      <line x1="52" y1="10" x2="52" y2="5" />
      <circle cx="52" cy="4" r="1.6" fill="currentColor" stroke="none" />
      <path d="M40 26 L42 34 L38 40" />
      <path d="M33 26 L33 35 L29 40" />
      <path d="M22 26 L20 35 L24 40" />
      <path d="M16 26 L14 34 L18 40" />
    </svg>
  );
}

/** Mobile manipulator: wheeled base with a two-link arm and gripper. */
export function ManipulatorIcon({ className }: P) {
  return (
    <svg className={className} viewBox="0 0 64 44" fill="none" stroke="currentColor" strokeWidth="2.4"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="12" y="26" width="34" height="10" rx="3" fill="currentColor" fillOpacity="0.18" />
      <circle cx="19" cy="38" r="3" /><circle cx="39" cy="38" r="3" />
      <path d="M24 26 L24 16 L40 8 L50 14" />
      <circle cx="24" cy="16" r="2" fill="currentColor" stroke="none" />
      <circle cx="40" cy="8" r="2" fill="currentColor" stroke="none" />
      <path d="M50 14 L54 12 M50 14 L53 18" />
    </svg>
  );
}

/** Humanoid silhouette: head, torso, arms and legs. */
export function HumanoidIcon({ className }: P) {
  return (
    <svg className={className} viewBox="0 0 64 44" fill="none" stroke="currentColor" strokeWidth="2.4"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="28" y="2" width="8" height="7" rx="2.5" fill="currentColor" fillOpacity="0.28" />
      <rect x="25" y="11" width="14" height="13" rx="3" fill="currentColor" fillOpacity="0.18" />
      <path d="M25 13 L20 21 L21 27" />
      <path d="M39 13 L44 21 L43 27" />
      <path d="M29 24 L28 33 L28 42" />
      <path d="M35 24 L36 33 L36 42" />
    </svg>
  );
}

export function RobotIcon({ kind, className }: P & { kind: RobotKind }) {
  if (kind === "humanoid") return <HumanoidIcon className={className} />;
  return kind === "mobile_manipulator" ? <ManipulatorIcon className={className} /> : <QuadrupedIcon className={className} />;
}

const base = { fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round", strokeLinejoin: "round" } as const;

export const CameraIcon = ({ className }: P) => (
  <svg className={className} viewBox="0 0 24 24" {...base}><path d="M3 7h11v10H3zM14 10l7-3v10l-7-3" /></svg>
);
export const AlertIcon = ({ className }: P) => (
  <svg className={className} viewBox="0 0 24 24" {...base}><path d="M12 3 2 20h20L12 3zM12 10v4M12 17h.01" /></svg>
);
export const BoxIcon = ({ className }: P) => (
  <svg className={className} viewBox="0 0 24 24" {...base}><path d="M3 7l9-4 9 4-9 4-9-4zM3 7v10l9 4 9-4V7M12 11v10" /></svg>
);
export const FleetIcon = ({ className }: P) => (
  <svg className={className} viewBox="0 0 24 24" {...base}><circle cx="7" cy="8" r="3" /><circle cx="17" cy="8" r="3" /><path d="M2 20c0-3 2-5 5-5s5 2 5 5M12 20c0-3 2-5 5-5s5 2 5 5" /></svg>
);
export const CubeIcon = ({ className }: P) => (
  <svg className={className} viewBox="0 0 24 24" {...base}><path d="M12 2 3 7v10l9 5 9-5V7l-9-5zM3 7l9 5 9-5M12 12v10" /></svg>
);
export const TargetIcon = ({ className }: P) => (
  <svg className={className} viewBox="0 0 24 24" {...base}><circle cx="12" cy="12" r="8" /><circle cx="12" cy="12" r="3" /><path d="M12 1v4M12 19v4M1 12h4M19 12h4" /></svg>
);
export const CloseIcon = ({ className }: P) => (
  <svg className={className} viewBox="0 0 24 24" {...base}><path d="M6 6l12 12M18 6 6 18" /></svg>
);

/** Payload / role icons for the fleet panel, keyed by payload id (and "humanoid" for the G1 role). */
export function PayloadIcon({ payload, className }: P & { payload: string }) {
  switch (payload) {
    case "scout_360": // lidar puck with scan rays
      return (
        <svg className={className} viewBox="0 0 24 24" {...base}>
          <rect x="8" y="9" width="8" height="6" rx="1.5" /><path d="M12 9V6M4 12h3M17 12h3M5.5 6.5l2 2M18.5 6.5l-2 2" />
        </svg>
      );
    case "d1_arm": // two-link arm with gripper
      return (
        <svg className={className} viewBox="0 0 24 24" {...base}>
          <path d="M4 20h7M7.5 20v-5l5-6 5 3" /><circle cx="7.5" cy="15" r="1.2" /><circle cx="12.5" cy="9" r="1.2" /><path d="M17.5 12l2.5-1M17.5 12l1.5 2.5" />
        </svg>
      );
    case "tote": // open crate
      return (
        <svg className={className} viewBox="0 0 24 24" {...base}>
          <path d="M3 9h18l-2 10H5L3 9zM8 9V6h8v3M9 13h6" />
        </svg>
      );
    case "humanoid":
      return (
        <svg className={className} viewBox="0 0 24 24" {...base}>
          <circle cx="12" cy="4.5" r="2" /><path d="M8 9h8l-1 6h-6zM9.5 15l-1 6M14.5 15l1 6M8 9l-3 5M16 9l3 5" />
        </svg>
      );
    default:
      return <svg className={className} viewBox="0 0 24 24" {...base}><circle cx="12" cy="12" r="3" /></svg>;
  }
}
