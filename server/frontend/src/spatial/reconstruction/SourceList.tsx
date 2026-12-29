/** Source titles by id, linked where the file gives an address. */
export function SourceList({ site, ids }: { site: { sources: { id: string; title: string; url?: string }[] }; ids: string[] }) {
  return (
    <ul className="recon-sources">
      {ids.map((id) => {
        const source = site.sources.find((entry) => entry.id === id);
        if (!source) return null;
        return (
          <li key={id}>
            {source.url ? <a href={source.url} target="_blank" rel="noreferrer">{source.title}</a> : source.title}
          </li>
        );
      })}
    </ul>
  );
}
