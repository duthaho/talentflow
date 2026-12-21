"use client";

import { Search } from "lucide-react";
import { usePathname, useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { CONTROL_CLASS } from "@/components/pipeline/form-fields";
import { Button } from "@/components/ui/button";
import { useSearch } from "@/lib/search/search-context";
import { validateTerm } from "@/lib/search/search";

export const SEARCH_PATH = "/search";

export function HeaderSearch() {
  const id = useId();
  const router = useRouter();
  const pathname = usePathname();
  const { submit } = useSearch();
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = validateTerm(value);
    if (!result.ok) {
      setError(result.error);
      return;
    }
    setError(null);
    submit(result.term);
    if (pathname !== SEARCH_PATH) router.push(SEARCH_PATH);
  }

  // The input has no name and the form no action, so even a native submit cannot put the term in the URL.
  return (
    <form role="search" aria-label="Candidates" onSubmit={onSubmit} className="relative flex min-w-0 max-w-sm flex-1 items-center gap-2">
      <label htmlFor={id} className="sr-only">
        Search candidates
      </label>
      <input
        id={id}
        type="search"
        value={value}
        onChange={(event) => {
          setValue(event.target.value);
          if (error) setError(null);
        }}
        placeholder="Search candidates"
        autoComplete="off"
        spellCheck={false}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-error` : undefined}
        className={CONTROL_CLASS}
      />
      <Button type="submit" size="sm" variant="secondary" aria-label="Search">
        <Search aria-hidden />
      </Button>
      {error && (
        <p id={`${id}-error`} role="alert" className="absolute top-full left-0 mt-1 rounded-md bg-background px-2 py-1 text-xs text-destructive shadow">
          {error}
        </p>
      )}
    </form>
  );
}
