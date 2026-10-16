import type { Card } from './types';

export function ProjectMark({ appearance }: { appearance: Card['project_appearance'] }) {
  const marker = appearance?.marker;
  return <span className="project-mark" data-project-color={appearance?.color || 'black'} aria-hidden="true">
    {marker?.kind === 'emoji' ? marker.emoji : appearance?.svg ? <span className="native-project-icon" dangerouslySetInnerHTML={{ __html: appearance.svg }} /> : <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"><path d="M3 7V5h6l2 2h10v12H3Z" /></svg>}
  </span>;
}
