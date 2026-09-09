import { useEffect, useState, useCallback } from "react";
import { useSearchParams } from "react-router-dom";
import api from "@/lib/api";
import Header from "@/components/Header";
import PinDialog from "@/components/PinDialog";
import { Search, Plus, ExternalLink, Loader2 } from "lucide-react";

export default function SearchPage() {
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(params.get("q") || "");
  const [results, setResults] = useState([]);
  const [page, setPage] = useState({ current: 1, total_pages: 0, total_results: 0 });
  const [loading, setLoading] = useState(false);
  const [pinImage, setPinImage] = useState(null);

  const runSearch = useCallback(async (query, pageNum, append = false) => {
    setLoading(true);
    try {
      const res = await api.get("/search", { params: { q: query, page: pageNum, size: 24 } });
      setResults((prev) => (append ? [...prev, ...res.data.results] : res.data.results));
      setPage(res.data.page || {});
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    runSearch(params.get("q") || "", 1, false);
  }, []); // eslint-disable-line

  const submit = (e) => {
    e.preventDefault();
    setParams(q ? { q } : {});
    runSearch(q, 1, false);
  };

  return (
    <div className="min-h-screen bg-parchment">
      <Header />
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        <h1 className="text-3xl font-serif font-bold text-ink">Search the Archive</h1>
        <p className="text-muted-foreground mt-1">Historic photographs from Archive Nepal. Pin any image to a collection.</p>

        <form onSubmit={submit} className="mt-5 flex gap-2 max-w-2xl">
          <div className="relative flex-1">
            <Search className="absolute left-4 top-1/2 -translate-y-1/2 h-5 w-5 text-stone-400" />
            <input
              data-testid="search-input"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search photographs…"
              className="w-full pl-11 pr-4 py-3 rounded-full bg-white border border-stoneline text-ink outline-none focus:ring-2 focus:ring-brick/40"
            />
          </div>
          <button data-testid="search-submit-btn" type="submit" className="bg-brick hover:bg-brick-dark text-parchment px-6 rounded-full font-semibold transition-colors">
            Search
          </button>
        </form>

        {page.total_results > 0 && (
          <p className="text-sm text-muted-foreground mt-4">{page.total_results.toLocaleString()} images found</p>
        )}

        {loading && results.length === 0 ? (
          <div className="flex justify-center py-24"><Loader2 className="h-8 w-8 animate-spin text-brick" /></div>
        ) : results.length === 0 ? (
          <div className="text-center py-24 text-muted-foreground">No results. Try a different search.</div>
        ) : (
          <div className="masonry columns-1 sm:columns-2 md:columns-3 lg:columns-4 mt-6">
            {results.map((item, i) => (
              <figure
                key={`${item.archive_id}-${i}`}
                data-testid="search-result-card"
                className="group relative rounded-lg overflow-hidden border border-stoneline bg-stone-100 shadow-sm hover:shadow-xl transition-all min-h-[180px]"
              >
                <img
                  src={item.image_url}
                  alt={item.title}
                  loading="lazy"
                  onError={(e) => { const f = e.target.closest("figure"); if (f) f.style.display = "none"; }}
                  className="w-full object-cover bg-stone-100"
                />
                <figcaption className="absolute inset-0 bg-gradient-to-t from-ink/85 via-ink/10 to-transparent opacity-0 group-hover:opacity-100 transition-opacity flex flex-col justify-end p-3">
                  <p className="text-parchment text-sm font-medium line-clamp-2">{item.title || "Untitled"}</p>
                  <p className="text-parchment/70 text-xs mt-0.5">{item.date}</p>
                  <div className="flex items-center gap-2 mt-2">
                    <button
                      data-testid="pin-to-collection-btn"
                      onClick={() => setPinImage(item)}
                      className="inline-flex items-center gap-1.5 bg-brick hover:bg-brick-dark text-parchment text-xs font-semibold px-3 py-1.5 rounded-full transition-colors"
                    >
                      <Plus className="h-3.5 w-3.5" /> Add
                    </button>
                    {item.link && (
                      <a href={item.link} target="_blank" rel="noreferrer" className="bg-parchment/90 text-ink p-1.5 rounded-full hover:bg-parchment">
                        <ExternalLink className="h-3.5 w-3.5" />
                      </a>
                    )}
                  </div>
                </figcaption>
              </figure>
            ))}
          </div>
        )}

        {results.length > 0 && page.current < page.total_pages && (
          <div className="flex justify-center mt-10">
            <button
              data-testid="load-more-btn"
              onClick={() => runSearch(params.get("q") || "", page.current + 1, true)}
              disabled={loading}
              className="inline-flex items-center gap-2 border border-brick text-brick hover:bg-brick hover:text-parchment px-6 py-2.5 rounded-full font-semibold transition-colors disabled:opacity-50"
            >
              {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : null} Load more
            </button>
          </div>
        )}
      </div>

      <PinDialog open={!!pinImage} onOpenChange={(v) => !v && setPinImage(null)} image={pinImage} />
    </div>
  );
}
