import { useState, useCallback, useEffect } from "react";
import { TrendingUp, BookOpen, Clock } from "lucide-react";
import SearchBar from "@/components/SearchBar";
import AnswerSection from "@/components/AnswerSection";
import SourceCard from "@/components/SourceCard";
import NewsCard from "@/components/NewsCard";
import ErrorMessage from "@/components/ErrorMessage";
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
  const [analytics, setAnalytics] = useState<{total: number; keywords: {word: string; count: number}[]} | null>(null);
  const [analyticsError, setAnalyticsError] = useState(false);
  const [searchState, setSearchState] = useState<"idle" | "loading" | "done" | "error">("idle");
  const [currentQuery, setCurrentQuery] = useState("");

  const [answer, setAnswer] = useState("");
  const [displayedAnswer, setDisplayedAnswer] = useState("");
  const [sources, setSources] = useState<any[]>([]);

  // 🕒 Format Date
  const formatDate = (date?: string) => {
    if (!date) return "";
    const value = new Date(date);
    return Number.isNaN(value.getTime()) ? "" : value.toLocaleString();
  };

  // 🔥 Fetch Trending News
  useEffect(() => {
    const fetchNews = async () => {
      try {
        const res = await fetch(`${API_BASE_URL}/top-news`);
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
      }
    };

    fetchNews();
  }, []);

  const fetchAnalytics = useCallback(async () => {
    setAnalyticsError(false);
    try {
      const response = await fetch(`${API_BASE_URL}/analytics/summary`);
      if (!response.ok) throw new Error("Analytics unavailable");
      const summary = await response.json();
      if (!Number.isInteger(summary.total) || !Array.isArray(summary.keywords)) {
        throw new Error("Invalid analytics response");
      }
      setAnalytics(summary);
    } catch {
      setAnalyticsError(true);
    }
  }, []);

  useEffect(() => { void fetchAnalytics(); }, [fetchAnalytics]);

  // 🔥 Search
  const handleSearch = useCallback(async (query: string) => {
    setCurrentQuery(query);
    setSearchState("loading");

    try {
      const res = await fetch(
        `${API_BASE_URL}/ask?query=${encodeURIComponent(query)}`
      );

      const data = await res.json();

      const fullAnswer = data.answer || "";

      setAnswer(fullAnswer);
      setDisplayedAnswer("");

      let i = 0;
      const interval = setInterval(() => {
        i++;
        setDisplayedAnswer(fullAnswer.slice(0, i));
        if (i >= fullAnswer.length) clearInterval(interval);
      }, 15);

      const formattedSources = (data.sources || []).map((s: any) => ({
        ...s,
        image_url: s.image,
        published_at: s.published_at, // ✅ NEW
      }));

      setSources(formattedSources);
      setSearchState("done");

    } catch (error) {
      console.error("API ERROR:", error);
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

          <SearchBar
            onSearch={handleSearch}
            isLoading={searchState === "loading"}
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

        {/* Answer */}
        {searchState === "done" && (
          <div className="space-y-6">
            <AnswerSection answer={displayedAnswer} query={currentQuery} />

            <div>
              <div className="flex items-center gap-2 mb-3">
                <BookOpen size={16} />
                <h2 className="text-sm font-semibold uppercase">Sources</h2>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {sources.map((s, i) => (
                  <div key={i} className="bg-white p-3 rounded shadow">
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

        {searchState === "error" && <ErrorMessage />}

        <section id="analytics" aria-labelledby="analytics-title">
          <h2 id="analytics-title" className="text-xl font-bold mb-3">News Analytics</h2>
          <div className="bg-card text-card-foreground border border-border p-4 rounded-xl" aria-live="polite">
            {analyticsError ? (
              <p>Analytics could not load. <button className="underline" onClick={fetchAnalytics}>Retry</button></p>
            ) : analytics ? (
              <>
                <p><strong>{analytics.total}</strong> AI and technology articles</p>
                <h3 className="font-semibold mt-3 mb-2">Top Keywords</h3>
                {analytics.keywords.length ? (
                  <ul className="flex flex-wrap gap-2">
                    {analytics.keywords.map(({ word, count }) => (
                      <li key={word} className="px-3 py-1 bg-primary/10 text-primary rounded-full text-sm">{word} ({count})</li>
                    ))}
                  </ul>
                ) : <p>Keywords appear after the first matching articles arrive.</p>}
              </>
            ) : <p>Loading analytics…</p>}
          </div>
        </section>

        {/* Trending */}
        <section id="headlines">
          <div className="flex items-center gap-2 mb-6">
            <TrendingUp size={20} />
            <h2 className="text-xl font-bold">AI and Technology News</h2>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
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



      </div>
    </div>
  );
};

export default Index;
