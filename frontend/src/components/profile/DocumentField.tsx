import type { ChangeEvent } from 'react';
import { FileText, Upload } from 'lucide-react';
import { toast } from 'sonner';

const ALLOWED_TYPES = ['application/pdf', 'image/jpeg', 'image/png', 'image/webp'];
const MAX_SIZE = 5 * 1024 * 1024;

interface DocumentFieldProps {
  file: File | null;
  onChange: (file: File) => void;
  /** What to upload, e.g. "your organisation's registration" */
  what: string;
}

/** Pick one private document: PDF, JPG, PNG or WEBP, up to 5 MB. Only the VOCHE team sees it. */
export function DocumentField({ file, onChange, what }: DocumentFieldProps) {
  const handleChange = (e: ChangeEvent<HTMLInputElement>) => {
    const selected = e.target.files?.[0];
    e.target.value = '';
    if (!selected) return;
    if (!ALLOWED_TYPES.includes(selected.type)) {
      toast.error('Invalid file type', { description: 'Please upload a PDF, JPG, PNG or WEBP file.' });
      return;
    }
    if (selected.size > MAX_SIZE) {
      toast.error('File too large', { description: 'Your document must be 5 MB or smaller.' });
      return;
    }
    onChange(selected);
  };

  return (
    <label className="block border-2 border-dashed border-border rounded-xl p-6 text-center cursor-pointer hover:border-primary-color hover:bg-primary-color/5 focus-within:border-primary-color focus-within:ring-2 focus-within:ring-primary-color/30 transition-all duration-300">
      <input type="file" accept=".pdf,.jpg,.jpeg,.png,.webp" onChange={handleChange} className="sr-only" />
      <Upload className="mx-auto mb-2 text-muted-foreground" size={24} />
      {file ? (
        <>
          <span className="font-bold flex items-center justify-center gap-2 break-all">
            <FileText size={16} className="shrink-0" />
            {file.name}
          </span>
          <span className="block text-xs text-muted-foreground mt-1">Click to choose a different file</span>
        </>
      ) : (
        <>
          <span className="block font-bold mb-1">Click to upload {what}</span>
          <span className="block text-xs text-muted-foreground">PDF, JPG, PNG or WEBP, up to 5 MB. Only the VOCHE team can see it.</span>
        </>
      )}
    </label>
  );
}
