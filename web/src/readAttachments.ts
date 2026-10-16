import type { Attachment } from './WorkComposer';
export async function readAttachments(files: File[], existing: Attachment[]): Promise<Attachment[]> {
  if (existing.length + files.length > 8 || files.some(file => file.size > 5 * 1024 * 1024) || files.reduce((n,file) => n + file.size, existing.reduce((n,file) => n + file.data.length * .75, 0)) > 10 * 1024 * 1024) throw new Error('Attach at most 8 files, 5 MB per file, and 10 MB in total.');
  return Promise.all(files.map(file => new Promise<Attachment>((resolve,reject) => { const reader = new FileReader(); reader.onload = () => resolve({ name:file.name, type:file.type, data:String(reader.result).split(',')[1] }); reader.onerror = () => reject(new Error('Cannot read this file.')); reader.readAsDataURL(file); })));
}
