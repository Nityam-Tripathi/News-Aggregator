import { useState, useCallback, useEffect, useRef } from "react";
import { TrendingUp, BookOpen, Clock } from "lucide-react";
import SearchBar from "@/components/SearchBar";
import { consumeAnswerStream } from "@/lib/answerStream";
import AnswerSection from "@/components/AnswerSection";
import SourceCard from "@/components/SourceCard";
import NewsCard from "@/components/NewsCard";
import { AnswerSkeleton, SourceSkeleton } from "@/components/SkeletonLoaders";

type NewsArticle = {
  id: string;
  title: string;
  url: string;
  description?: string;
  image?: string;
  published_at?: string; // ✅ NEW
  bookmarked?: boolean;
};

const API_BASE_URL =
  import.meta.env.VITE_API_URL ||
  import.meta.env.VITE_API_BASE_URL ||
  "http://127.0.0.1:8000";

const Index = () => {
  const [articles, setArticles] = useState<NewsArticle[]>([]);
  const [analyticsData, setAnalyticsData] = useState<any[]>([]);
  const [searchState, setSearchState] = useState<"idle" | "loading" | "streaming" | "done" | "error">("idle");
  const [currentQuery, setCurrentQuery] = useState("");

  const [errorMessage, setErrorMessage] = useState("");
  const [freshness, setFreshness] = useState<{stale: boolean; latest_published_at: string | null} | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    fetch(`${API_BASE_URL}/freshness`, {signal: controller.signal})
      .then(r => { if (!r.ok) throw new Error("Freshness unavailable"); return r.json(); })
      .then(data => setFreshness(data)).catch(() => {});
    return () => controller.abort();
  }, []);
  const [newsError, setNewsError] = useState(false);
  const [analyticsError, setAnalyticsError] = useState(false);
  const searchController = useRef<AbortController | null>(null);
  useEffect(() => () => searchController.current?.abort(), []);
  const [displayedAnswer, setDisplayedAnswer] = useState("");
  const [sources, setSources] = useState<any[]>([]);

  // 🕒 Format Date
  const formatDate = (date?: string) => {
    if (!date) return "";
    const parsed = new Date(date);
    return Number.isNaN(parsed.getTime()) ? "" : parsed.toLocaleString();
  };

  // 🔥 Fetch Trending News
  useEffect(() => {
    const fetchNews = async () => {
      try {
        const res = await fetch(`${API_BASE_URL}/top-news`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();

        const formatted = data.map((item: any, index: number) => ({
          id: index.toString(),
          title: item.title,
          url: item.url,
          description: item.content || "Click to read full article",
          image: item.image || "",
          published_at: item.published_at, // ✅ NEW
          bookmarked: false,
        }));

        setArticles(formatted);
      } catch (error) {
        console.error("Failed to fetch news", error);
        setNewsError(true);
      }
    };

    fetchNews();
  }, []);

  // 🔥 Fetch Analytics
  useEffect(() => {
    const fetchAnalytics = async () => {
      try {
        const res = await fetch(`${API_BASE_URL}/analytics`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        setAnalyticsData(data);
      } catch (error) {
        console.error("Analytics fetch error:", error);
        setAnalyticsError(true);
      }
    };

    fetchAnalytics();
  }, []);

  // 🧠 Keywords
  const getTopKeywords = () => {
    if (!Array.isArray(analyticsData)) return [];
    const text = analyticsData.map((a) => a.title + " " + a.content).join(" ");
    const words = text.toLowerCase().split(/\W+/);

    const freq: any = {};
    words.forEach((w) => {
      if (w.length > 4) freq[w] = (freq[w] || 0) + 1;
    });

    return Object.entries(freq)
      .sort((a: any, b: any) => b[1] - a[1])
      .slice(0, 6);
  };

  // 🔥 Search
  const handleSearch = useCallback(async (query: string) => {
    query = query.trim();
    if (!query) return;
    searchController.current?.abort();
    const controller = new AbortController();
    searchController.current = controller;
    setCurrentQuery(query);
    setSearchState("loading");
    setErrorMessage("");
    setDisplayedAnswer("");
    setSources([]);
    try {
      const res = await fetch(
        `${API_BASE_URL}/ask/stream?query=${encodeURIComponent(query)}`,
        { signal: controller.signal, headers: { Accept: "text/event-stream" } }
      );
      if (!res.ok) {
        throw new Error(res.status === 429 ? "Too many searches. Please wait a minute and retry."
          : res.status === 503 ? "AI search is temporarily unavailable. Please try again shortly."
          : "Search failed. Please try again.");
      }
      await consumeAnswerStream(res, {
        onSources: (items) => {
          if (controller.signal.aborted) return;
          setSources(items.map((s: any) => ({
            ...s, image_url: s.image, published_at: s.published_at,
            source: (() => { try { return new URL(s.url).hostname; } catch { return "News source"; } })(),
            publishDate: ""
          })));
        },
        onReplace: (text) => {
          if (!controller.signal.aborted) setDisplayedAnswer(text);
        },
        onDelta: (delta) => {
          if (controller.signal.aborted) return;
          setDisplayedAnswer(prev => prev + delta);
          setSearchState("streaming");
        }
      });
      if (!controller.signal.aborted) setSearchState("done");
    } catch (error) {
      if (controller.signal.aborted) return;
      setErrorMessage(error instanceof Error ? error.message : "Search failed. Please retry.");
      setSearchState("error");
    }
  }, []);

  const handleBookmark = useCallback((id: string) => {
    setArticles((prev) =>
      prev.map((a) =>
        a.id === id ? { ...a, bookmarked: !a.bookmarked } : a
      )
    );
  }, []);

  return (
    <div className="min-h-screen">
      {/* Hero */}
      <section className={`transition-all duration-500 ${searchState === "idle" ? "pt-24 pb-16" : "pt-8 pb-6"}`}>
        <div className="max-w-3xl mx-auto px-4 text-center">
          <h1 className="text-4xl md:text-5xl font-bold mb-3">
            News<span className="text-primary">AI</span>
          </h1>

          <p className="text-sm text-muted-foreground mb-3" role="status">{freshness ? (freshness.stale ? "News may be outdated. Answers use stored articles." : "Answers use stored news articles.") : "News freshness not verified."}{freshness?.latest_published_at ? ` Latest stored publication: ${formatDate(freshness.latest_published_at)}.` : ""}</p>
          <SearchBar
            onSearch={handleSearch}
            isLoading={searchState === "loading" || searchState === "streaming"}
            large={searchState === "idle"}
          />
        </div>
      </section>

      <div className="max-w-6xl mx-auto px-4 pb-16 space-y-10">

        {/* Loading */}
        {searchState === "loading" && (
          <div className="space-y-6">
            <AnswerSkeleton />
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {[0, 1, 2, 3].map((i) => <SourceSkeleton key={i} />)}
            </div>
          </div>
        )}

        {searchState === "error" && (
          <p role="alert" className="text-center">
            {sources.length > 0 ? "The AI answer is unavailable. You can still read the matching articles below." : errorMessage}
          </p>
        )}

        {/* Answer */}
        {(searchState === "done" || searchState === "streaming" || (searchState === "error" && sources.length > 0)) && (
          <div className="space-y-6">
            {searchState !== "error" && <AnswerSection answer={displayedAnswer} query={currentQuery} sourceCount={sources.length} provisional={searchState === "streaming"} />}
            {searchState === "streaming" && <p role="status" className="text-sm text-muted-foreground">Generating answer…</p>}

            <div>
              <div className="flex items-center gap-2 mb-3">
                <BookOpen size={16} />
                <h2 className="text-sm font-semibold uppercase">Sources</h2>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {sources.map((s, i) => (
                  <div key={i} id={`source-${i+1}`} className="bg-white p-3 rounded shadow scroll-mt-24">
                    <span className="text-xs font-semibold text-primary">[{i+1}]</span>
                    <SourceCard source={s} index={i} />

                    {/* 🕒 Source time */}
                    <div className="flex items-center gap-1 text-xs text-gray-500 mt-1">
                      <Clock size={12} />
                      {formatDate(s.published_at)}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}

        {/* Trending */}
        <section>
          <div className="flex items-center gap-2 mb-6">
            <TrendingUp size={20} />
            <h2 className="text-xl font-bold">Trending News</h2>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
            {newsError && <p role="alert">News is temporarily unavailable.</p>}
            {articles.map((article, i) => (
              <div key={article.id} className="relative">
                <NewsCard
                  article={article}
                  index={i}
                  onBookmark={handleBookmark}
                />

                {/* 🕒 Trending time */}
                <div className="absolute bottom-2 left-2 flex items-center gap-1 text-xs bg-white/80 px-2 py-1 rounded">
                  <Clock size={12} />
                  {formatDate(article.published_at)}
                </div>
              </div>
            ))}
          </div>
        </section>

        {/* Analytics */}
        <section>
          <h2 className="text-xl font-bold mb-4">📊 News Analytics</h2>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div className="bg-white p-4 rounded-xl shadow">
              <h3 className="text-sm text-muted-foreground">Total Articles</h3>
              <p className="text-2xl font-bold">{analyticsError ? "Unavailable" : analyticsData.length}</p>
            </div>

            <div className="bg-white p-4 rounded-xl shadow col-span-2">
              <h3 className="text-sm text-muted-foreground mb-2">Top Keywords</h3>
              <div className="flex flex-wrap gap-2">
                {getTopKeywords().map(([word, count]: any, i: number) => (
                  <span
                    key={i}
                    className="px-3 py-1 bg-primary/10 text-primary rounded-full text-sm"
                  >
                    {word} ({count})
                  </span>
                ))}
              </div>
            </div>
          </div>
        </section>

      </div>
    </div>
  );
};

export default Index;
