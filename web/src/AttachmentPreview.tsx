import { useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import type { Attachment } from './WorkComposer';

function ImagePreview({ file, close, trigger }: { file: Attachment; close: () => void; trigger: HTMLButtonElement | null }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const [actualSize, setActualSize] = useState(false);
  useLayoutEffect(() => {
    const element = dialog.current!;
    element.showModal();
    closeButton.current?.focus();
    return () => {
      element.close();
      if (trigger?.isConnected) trigger.focus({ preventScroll:true });
    };
  }, [trigger]);
  return createPortal(<dialog ref={dialog} className="image-preview" aria-label={`Image: ${file.name}`}
    onCancel={event => { event.preventDefault(); close(); }}
    onPointerDown={event => event.stopPropagation()} onDoubleClick={event => event.stopPropagation()}
    onDragStart={event => { event.preventDefault(); event.stopPropagation(); }}
    onKeyDown={event => {
      event.stopPropagation();
      if (event.key === 'Escape') { event.preventDefault(); close(); }
      if (event.key === 'Tab') {
        const items = Array.from(event.currentTarget.querySelectorAll<HTMLElement>('button,[tabindex="0"]'));
        const next = event.shiftKey ? items[0] : items[items.length - 1];
        if (document.activeElement === next) { event.preventDefault(); (event.shiftKey ? items[items.length - 1] : items[0]).focus(); }
      }
    }}
    onClick={event => {
      event.stopPropagation();
      if (event.target !== event.currentTarget) return;
      const bounds = event.currentTarget.getBoundingClientRect();
      if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) close();
    }}>
    <header className="image-preview-header"><span>{file.name}</span><button type="button" aria-pressed={actualSize} onClick={() => setActualSize(value => !value)}>{actualSize ? 'Fit Image' : 'Actual Size'}</button><button ref={closeButton} type="button" aria-label="Close Image" onClick={close}>×</button></header>
    <div className={`image-preview-body${actualSize ? ' image-actual-size' : ''}`} tabIndex={0} aria-label="Image Area"><img draggable={false} alt={file.name} src={`data:${file.type};base64,${file.data}`} /></div>
  </dialog>, document.body);
}

export function AttachmentPreview({ file }: { file: Attachment }) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  if (!['image/png','image/jpeg','image/gif','image/webp'].includes(file.type)) return <span title={file.name}>{file.name}</span>;
  return <><button ref={trigger} type="button" className="attachment-preview" aria-label={`Open image: ${file.name}`} aria-haspopup="dialog" title={`Open image: ${file.name}`} draggable={false}
    onPointerDown={event => event.stopPropagation()} onDoubleClick={event => event.stopPropagation()}
    onDragStart={event => { event.preventDefault(); event.stopPropagation(); }}
    onClick={event => { event.stopPropagation(); setOpen(true); }}>
    <img draggable={false} alt="" src={`data:${file.type};base64,${file.data}`} /><span>{file.name}</span>
  </button>{open && <ImagePreview file={file} trigger={trigger.current} close={() => setOpen(false)} />}</>;
}
