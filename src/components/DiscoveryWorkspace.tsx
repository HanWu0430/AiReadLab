import { useEffect, useMemo, useState } from "react";
import {
  BookmarkPlus,
  CloudDownload,
  Compass,
  Download,
  Edit3,
  Eraser,
  FileCheck2,
  FilePlus2,
  FileText,
  Link2,
  ListTree,
  Plus,
  RefreshCw,
  Rss,
  Save,
  Search,
  Sparkles,
  Trash2,
  X
} from "lucide-react";
import { api } from "../api";
import { ARXIV_CATEGORY_OPTIONS } from "../constants";
import {
  dateTimeLabel,
  discoveryAuthorsPreview,
  discoveryBatchResultDetail,
  discoveryBatchStatusClass,
  discoveryBatchStatusLabel,
  discoveryCandidateKey,
  discoveryCandidateStatusLabel,
  discoveryCandidatesToCsv,
  discoveryCandidatesToMarkdown,
  discoveryDownloadedFileLabel,
  discoveryPdfCheckLabel,
  discoveryPdfCheckMessage,
  discoverySourceLabel,
  downloadTextFile,
  filterAndSortDiscoveryCandidates,
  selectedDiscoveryCandidates
} from "../lib/utils";
import type {
  DiscoveryBatchImportResult,
  DiscoveryCandidate,
  DiscoveryCandidatePoolItem,
  DiscoveryPdfCheckResult,
  DiscoveryProfile,
  DiscoveryProfileCounts,
  DiscoveryProfilePayload,
  DiscoveryRefreshResult,
  DiscoverySearchResult
} from "../types";
import type { ConfirmOptions, PromptOptions } from "./ConfirmDialog";
import { AiLiteratureSearchView } from "./papertable/AiLiteratureSearchView";

type DiscoverySort = "submitted-desc" | "relevance" | "year-desc" | "citations-desc";
type DiscoveryMode = "subscriptions" | "search" | "ai";
type ProfileEditorMode = "closed" | "create" | "edit";

type ProfileFormDraft = {
  name: string;
  query: string;
  source: string;
  arxivCategory: string;
  yearFrom: string;
  yearTo: string;
  onlyOpenAccess: boolean;
  onlyWithPdf: boolean;
  sort: DiscoverySort;
  clearUnkept: boolean;
};

const EMPTY_COUNTS: DiscoveryProfileCounts = {
  total: 0,
  new: 0,
  saved: 0,
  ignored: 0,
  imported: 0
};

const EMPTY_DRAFT: ProfileFormDraft = {
  name: "",
  query: "",
  source: "arxiv",
  arxivCategory: "",
  yearFrom: "",
  yearTo: "",
  onlyOpenAccess: false,
  onlyWithPdf: false,
  sort: "submitted-desc",
  clearUnkept: false
};

function normalizeSort(sort?: string | null): DiscoverySort {
  return sort === "year-desc" || sort === "citations-desc" || sort === "relevance" ? sort : "submitted-desc";
}

function effectiveProfileQuery(profile: DiscoveryProfile): string {
  const trimmed = (profile.query ?? "").trim();
  if (trimmed || profile.arxivCategory) {
    return trimmed;
  }
  return (profile.name ?? "").trim();
}

function profileToDraft(profile: DiscoveryProfile): ProfileFormDraft {
  return {
    name: profile.name,
    query: effectiveProfileQuery(profile),
    source: profile.source || "arxiv",
    arxivCategory: profile.arxivCategory ?? "",
    yearFrom: profile.yearFrom ? String(profile.yearFrom) : "",
    yearTo: profile.yearTo ? String(profile.yearTo) : "",
    onlyOpenAccess: Boolean(profile.onlyOpenAccess),
    onlyWithPdf: Boolean(profile.onlyWithPdf),
    sort: normalizeSort(profile.sort),
    clearUnkept: false
  };
}

function profileConditionSummary(profile: DiscoveryProfile): string {
  const sourceText = profile.source === "arxiv" ? "arXiv" : discoverySourceLabel(profile.source);
  const parts = [sourceText];
  if (profile.arxivCategory) {
    parts.push(profile.arxivCategory);
  }
  const kw = effectiveProfileQuery(profile);
  if (kw) {
    parts.push(`“${kw}”`);
  }
  return parts.join(" · ");
}

function validateAndBuildPayload(draft: ProfileFormDraft, extra?: Partial<DiscoveryProfilePayload>): DiscoveryProfilePayload {
  const canUseCategory = draft.source === "auto" || draft.source === "arxiv";
  const arxivCategory = canUseCategory ? draft.arxivCategory.trim() || null : null;
  let query = draft.query.trim();
  let name = draft.name.trim();
  if (!query && !arxivCategory && name.length >= 2) {
    query = name;
  }
  if (!name) {
    name = query || (arxivCategory ? `arXiv ${arxivCategory}` : "");
  }
  if (!name) {
    throw new Error("请填写检索关键词、方向名称，或在 arXiv 来源下选择分类。");
  }
  if (query.length < 2 && !arxivCategory) {
    throw new Error("请至少输入 2 个字符的检索关键词，或在 arXiv 来源下选择分类。");
  }
  const yearFrom = draft.yearFrom.trim() ? Number(draft.yearFrom) : null;
  const yearTo = draft.yearTo.trim() ? Number(draft.yearTo) : null;
  if ((yearFrom !== null && !Number.isInteger(yearFrom)) || (yearTo !== null && !Number.isInteger(yearTo))) {
    throw new Error("年份范围只能填写整数年份。");
  }
  if (yearFrom !== null && yearTo !== null && yearFrom > yearTo) {
    throw new Error("起始年份不能大于结束年份。");
  }
  return {
    name,
    query,
    source: draft.source,
    arxivCategory,
    yearFrom,
    yearTo,
    onlyOpenAccess: draft.onlyOpenAccess,
    onlyWithPdf: draft.onlyWithPdf,
    sort: draft.sort,
    ...extra
  };
}

export type DiscoveryWorkspaceProps = {
  busy: boolean;
  onboardingTargetId?: string | null;
  pendingPapertableOpen?: { id: number; sessionId: string; tableId: string } | null;
  run: (label: string, action: () => Promise<void>) => Promise<void>;
  setMessage: (message: string) => void;
  confirmAsk: (options: ConfirmOptions, onConfirm: () => void | Promise<void>) => void;
  promptAsk: (options: PromptOptions, onConfirm: (value: string) => void | Promise<void>) => void;
  onLibraryChanged: (focusPaperId?: number) => Promise<void>;
  onOpenPaper: (paperId: number, title?: string) => Promise<void>;
};

export function DiscoveryWorkspace({
  busy,
  onboardingTargetId,
  pendingPapertableOpen,
  run,
  setMessage,
  confirmAsk,
  promptAsk,
  onLibraryChanged,
  onOpenPaper
}: DiscoveryWorkspaceProps) {
  const [viewMode, setViewMode] = useState<DiscoveryMode>("subscriptions");

  useEffect(() => {
    if (pendingPapertableOpen) {
      setViewMode("ai");
    }
  }, [pendingPapertableOpen?.id]);

  // ── 模式 1：方向订阅与候选池（独立状态，不被临时检索干扰） ──
  const [profiles, setProfiles] = useState<DiscoveryProfile[]>([]);
  const [selectedProfileId, setSelectedProfileId] = useState<number | null>(null);
  const [editorMode, setEditorMode] = useState<ProfileEditorMode>("closed");
  const [draft, setDraft] = useState<ProfileFormDraft>(EMPTY_DRAFT);

  const [poolItems, setPoolItems] = useState<DiscoveryCandidatePoolItem[]>([]);
  const [poolStatus, setPoolStatus] = useState("all");
  const [poolFilterQuery, setPoolFilterQuery] = useState("");
  const [poolHideIgnored, setPoolHideIgnored] = useState(false);
  const [poolOnlyOpenAccess, setPoolOnlyOpenAccess] = useState(false);
  const [poolOnlyWithPdf, setPoolOnlyWithPdf] = useState(false);
  const [poolSort, setPoolSort] = useState<DiscoverySort>("submitted-desc");
  const [selectedPoolIds, setSelectedPoolIds] = useState<number[]>([]);
  const [refreshResult, setRefreshResult] = useState<DiscoveryRefreshResult | null>(null);
  const [poolBatchResult, setPoolBatchResult] = useState<DiscoveryBatchImportResult | null>(null);

  // ── 模式 2：快速临时检索（独立状态） ──
  const [quickQuery, setQuickQuery] = useState("");
  const [quickSource, setQuickSource] = useState("arxiv");
  const [quickCategory, setQuickCategory] = useState("");
  const [quickYearFrom, setQuickYearFrom] = useState("");
  const [quickYearTo, setQuickYearTo] = useState("");
  const [quickSort, setQuickSort] = useState<DiscoverySort>("submitted-desc");
  const [quickOnlyOpenAccess, setQuickOnlyOpenAccess] = useState(false);
  const [quickOnlyWithPdf, setQuickOnlyWithPdf] = useState(false);
  const [quickHideExisting, setQuickHideExisting] = useState(false);
  const [quickResult, setQuickResult] = useState<DiscoverySearchResult | null>(null);
  const [selectedQuickKeys, setSelectedQuickKeys] = useState<string[]>([]);
  const [quickBatchResult, setQuickBatchResult] = useState<DiscoveryBatchImportResult | null>(null);

  // 按创建顺序稳定展示订阅卡片，避免刷新某个方向后卡片跳位
  const orderedProfiles = useMemo(
    () => [...profiles].sort((a, b) => a.id - b.id),
    [profiles]
  );

  const selectedProfile = useMemo(
    () => profiles.find((item) => item.id === selectedProfileId) ?? null,
    [profiles, selectedProfileId]
  );

  const totalNewAcrossProfiles = useMemo(
    () => profiles.reduce((acc, item) => acc + (item.counts?.new ?? 0), 0),
    [profiles]
  );

  const visiblePoolItems = useMemo(() => {
    const keyword = poolFilterQuery.trim().toLowerCase();
    if (!keyword) {
      return poolItems;
    }
    return poolItems.filter((item) => {
      const haystack = [
        item.title,
        discoveryAuthorsPreview(item.authors),
        item.venue,
        item.comment,
        item.note,
        item.arxiv_id,
        item.doi
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return haystack.includes(keyword);
    });
  }, [poolItems, poolFilterQuery]);

  const selectedPoolItems = useMemo(
    () => visiblePoolItems.filter((item) => selectedPoolIds.includes(item.id)),
    [visiblePoolItems, selectedPoolIds]
  );
  const selectedPoolWithPdf = selectedPoolItems.filter((item) => item.status !== "imported" && Boolean(item.pdfUrl || item.arxiv_id)).length;

  const visibleQuickCandidates = useMemo(
    () =>
      filterAndSortDiscoveryCandidates(quickResult?.results ?? [], {
        sort: quickSort,
        onlyOpenAccess: quickOnlyOpenAccess,
        onlyWithPdf: quickOnlyWithPdf,
        hideExisting: quickHideExisting
      }),
    [quickResult, quickSort, quickOnlyOpenAccess, quickOnlyWithPdf, quickHideExisting]
  );

  const selectedQuickStats = useMemo(() => {
    const selectedNew = selectedDiscoveryCandidates(visibleQuickCandidates, selectedQuickKeys).filter(
      (item) => !item.existingPaperId
    );
    return {
      selectedNew: selectedNew.length,
      selectedWithPdf: selectedNew.filter((item) => Boolean(item.pdfUrl || item.arxiv_id)).length,
      visibleNew: visibleQuickCandidates.filter((item) => !item.existingPaperId).length
    };
  }, [visibleQuickCandidates, selectedQuickKeys]);

  function syncPoolFiltersFromProfile(profile: DiscoveryProfile | null) {
    if (!profile) {
      setPoolStatus("all");
      setPoolOnlyOpenAccess(false);
      setPoolOnlyWithPdf(false);
      setPoolSort("submitted-desc");
      return;
    }
    setPoolStatus("all");
    setPoolFilterQuery("");
    setPoolOnlyOpenAccess(Boolean(profile.onlyOpenAccess));
    setPoolOnlyWithPdf(Boolean(profile.onlyWithPdf));
    setPoolSort(normalizeSort(profile.sort));
  }

  async function loadPool(
    profileId = selectedProfileId,
    overrides?: {
      status?: string;
      hideIgnored?: boolean;
      onlyOpenAccess?: boolean;
      onlyWithPdf?: boolean;
      sort?: DiscoverySort;
    }
  ) {
    if (!profileId) {
      setPoolItems([]);
      setSelectedPoolIds([]);
      return;
    }
    const statusValue = overrides?.status ?? poolStatus;
    const items = await api.listDiscoveryCandidates({
      profileId,
      status: statusValue === "all" ? "" : statusValue,
      hideIgnored: overrides?.hideIgnored ?? poolHideIgnored,
      onlyOpenAccess: overrides?.onlyOpenAccess ?? poolOnlyOpenAccess,
      onlyWithPdf: overrides?.onlyWithPdf ?? poolOnlyWithPdf,
      sort: overrides?.sort ?? poolSort,
      limit: 100
    });
    setPoolItems(items);
    setSelectedPoolIds((current) => current.filter((id) => items.some((item) => item.id === id)));
  }

  async function loadProfiles(
    preferredId?: number | "first" | null,
    options: { syncFilters?: boolean; preserveRefreshBanner?: boolean } = {}
  ) {
    const { syncFilters = true, preserveRefreshBanner = false } = options;
    const fetched = await api.listDiscoveryProfiles();
    setProfiles(fetched);
    const sorted = [...fetched].sort((a, b) => a.id - b.id);
    const nextProfile =
      preferredId === null
        ? null
        : typeof preferredId === "number"
          ? fetched.find((item) => item.id === preferredId) ?? sorted[0] ?? null
          : sorted[0] ?? null;

    setSelectedProfileId(nextProfile?.id ?? null);
    if (!preserveRefreshBanner) {
      setRefreshResult(null);
    }
    if (fetched.length === 0) {
      setEditorMode("create");
      setDraft(EMPTY_DRAFT);
      setPoolItems([]);
      setSelectedPoolIds([]);
      return;
    }
    if (nextProfile && syncFilters) {
      syncPoolFiltersFromProfile(nextProfile);
      await loadPool(nextProfile.id, {
        status: "all",
        onlyOpenAccess: Boolean(nextProfile.onlyOpenAccess),
        onlyWithPdf: Boolean(nextProfile.onlyWithPdf),
        sort: normalizeSort(nextProfile.sort)
      });
    } else if (nextProfile) {
      await loadPool(nextProfile.id);
    }
  }

  useEffect(() => {
    loadProfiles().catch((error) => setMessage(error instanceof Error ? error.message : String(error)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (onboardingTargetId === "discovery-search" || onboardingTargetId === "discovery-filters") {
      setViewMode("search");
    } else if (onboardingTargetId === "discovery-profile") {
      setViewMode("subscriptions");
    } else if (onboardingTargetId === "discovery-ai" || onboardingTargetId === "discovery-table") {
      setViewMode("ai");
    }
  }, [onboardingTargetId]);

  useEffect(() => {
    if (!selectedProfileId) {
      setPoolItems([]);
      setSelectedPoolIds([]);
      return;
    }
    loadPool(selectedProfileId).catch((error) => setMessage(error instanceof Error ? error.message : String(error)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedProfileId, poolStatus, poolHideIgnored, poolOnlyOpenAccess, poolOnlyWithPdf, poolSort]);

  useEffect(() => {
    if (selectedQuickKeys.length === 0) {
      return;
    }
    const visibleKeys = new Set(visibleQuickCandidates.map(discoveryCandidateKey));
    setSelectedQuickKeys((current) => current.filter((key) => visibleKeys.has(key)));
  }, [visibleQuickCandidates, selectedQuickKeys.length]);

  function selectProfileCard(profile: DiscoveryProfile) {
    setSelectedProfileId(profile.id);
    setEditorMode("closed");
    setRefreshResult(null);
    setPoolBatchResult(null);
    setSelectedPoolIds([]);
    syncPoolFiltersFromProfile(profile);
    void loadPool(profile.id, {
      status: "all",
      onlyOpenAccess: Boolean(profile.onlyOpenAccess),
      onlyWithPdf: Boolean(profile.onlyWithPdf),
      sort: normalizeSort(profile.sort)
    });
  }

  function openCreateEditor(seed?: Partial<ProfileFormDraft>) {
    setViewMode("subscriptions");
    setEditorMode("create");
    setDraft({ ...EMPTY_DRAFT, ...seed });
  }

  function openEditEditor() {
    if (!selectedProfile) {
      return;
    }
    setEditorMode("edit");
    setDraft(profileToDraft(selectedProfile));
  }

  function updateDraftField<K extends keyof ProfileFormDraft>(key: K, value: ProfileFormDraft[K]) {
    setDraft((prev) => {
      const next = { ...prev, [key]: value };
      // 编辑已有方向时，若核心检索词/来源/分类发生了变化，自动勾选「清理旧的未收藏/未导入候选」方便纠错换词
      if (editorMode === "edit" && selectedProfile && (key === "query" || key === "source" || key === "arxivCategory")) {
        const coreChanged =
          next.query.trim() !== effectiveProfileQuery(selectedProfile) ||
          next.source !== (selectedProfile.source || "arxiv") ||
          (next.arxivCategory.trim() || null) !== (selectedProfile.arxivCategory ?? null);
        next.clearUnkept = coreChanged;
      }
      return next;
    });
  }

  async function submitCreateProfile(autoRefresh = true) {
    let payload: DiscoveryProfilePayload;
    try {
      payload = validateAndBuildPayload(draft);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
      return;
    }
    await run(autoRefresh ? "正在创建订阅方向并拉取最新论文" : "正在保存订阅方向", async () => {
      const created = await api.createDiscoveryProfile(payload);
      setEditorMode("closed");
      if (autoRefresh) {
        try {
          const refreshed = await api.refreshDiscoveryProfile(created.id);
          setRefreshResult(refreshed);
          await loadProfiles(created.id, { syncFilters: true, preserveRefreshBanner: true });
          const warning = refreshed.errors?.length ? `（${refreshed.errors.length} 个来源暂不可用）` : "";
          setMessage(`已创建“${created.name}”并拉取 ${refreshed.newCount} 篇候选论文${warning}`);
          return;
        } catch (refreshErr) {
          await loadProfiles(created.id, { syncFilters: true });
          const errText = refreshErr instanceof Error ? refreshErr.message : String(refreshErr);
          setMessage(`方向“${created.name}”已保存，但首次拉取失败：${errText}`);
          return;
        }
      }
      await loadProfiles(created.id, { syncFilters: true });
      setMessage(`研究方向已保存：${created.name}`);
    });
  }

  async function submitUpdateProfile(autoRefresh: boolean) {
    if (!selectedProfile) {
      return;
    }
    let payload: DiscoveryProfilePayload;
    try {
      payload = validateAndBuildPayload(draft, { clearUnkept: draft.clearUnkept });
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
      return;
    }
    await run(autoRefresh ? "正在更新条件并重新拉取最新论文" : "正在保存研究方向条件", async () => {
      const updated = await api.updateDiscoveryProfile(selectedProfile.id, payload);
      setEditorMode("closed");
      if (autoRefresh) {
        const refreshed = await api.refreshDiscoveryProfile(updated.id);
        setRefreshResult(refreshed);
        await loadProfiles(updated.id, { syncFilters: true, preserveRefreshBanner: true });
        const warning = refreshed.errors?.length ? `，${refreshed.errors.length} 个来源暂不可用` : "";
        setMessage(`已更新“${updated.name}”并刷新：新增 ${refreshed.newCount} 篇，更新 ${refreshed.updatedCount} 篇${warning}`);
        return;
      }
      await loadProfiles(updated.id, { syncFilters: true });
      setMessage(`研究方向条件已更新：${updated.name}`);
    });
  }

  function handleDeleteSelectedProfile() {
    if (!selectedProfile) {
      return;
    }
    const target = selectedProfile;
    confirmAsk(
      {
        title: "确认删除订阅方向",
        detail: `确认删除研究方向“${target.name}”及其名下的候选论文池吗？（已导入本地文献库的论文不受影响）`,
        confirmLabel: "删除方向",
        danger: true
      },
      () =>
        run("正在删除研究方向", async () => {
          await api.deleteDiscoveryProfile(target.id);
          setEditorMode("closed");
          setRefreshResult(null);
          setPoolBatchResult(null);
          await loadProfiles("first", { syncFilters: true });
          setMessage(`研究方向已删除：${target.name}`);
        })
    );
  }

  function handleClearUnkeptCandidates() {
    if (!selectedProfile) {
      return;
    }
    const target = selectedProfile;
    confirmAsk(
      {
        title: "清理未收藏/未导入候选",
        detail: `将清空“${target.name}”候选池中处于「新候选」和「已忽略」状态的记录，保留「已收藏」与「已导入」的论文。继续吗？`,
        confirmLabel: "确认清理"
      },
      () =>
        run("正在清理候选池", async () => {
          const res = await api.clearDiscoveryProfileCandidates(target.id, "unkept");
          setRefreshResult(null);
          await loadProfiles(target.id, { syncFilters: false });
          setMessage(`已清理 ${res.deleted} 篇未收藏/未导入候选`);
        })
    );
  }

  async function refreshSelectedProfile() {
    if (!selectedProfile) {
      setMessage("请先创建或选择一个订阅方向。");
      return;
    }
    await run("正在刷新研究方向最新论文", async () => {
      const result = await api.refreshDiscoveryProfile(selectedProfile.id);
      setRefreshResult(result);
      setSelectedPoolIds([]);
      await loadProfiles(selectedProfile.id, { syncFilters: false, preserveRefreshBanner: true });
      const warning = result.errors?.length ? `，${result.errors.length} 个来源暂不可用` : "";
      setMessage(`刷新完成：新增 ${result.newCount} 篇，更新 ${result.updatedCount} 篇，已见 ${result.seenCount} 篇${warning}`);
    });
  }

  async function refreshAllProfiles() {
    if (profiles.length === 0) {
      return;
    }
    await run(`正在批量刷新全部 ${profiles.length} 个研究方向`, async () => {
      const result = await api.refreshAllDiscoveryProfiles();
      await loadProfiles(selectedProfileId ?? "first", { syncFilters: false });
      const failNote = result.failedProfiles ? `，${result.failedProfiles} 个方向失败` : "";
      setMessage(`全部刷新完成：共刷新 ${result.refreshedProfiles} 个方向，新增 ${result.newCount} 篇论文${failNote}`);
    });
  }

  async function updatePoolItem(item: DiscoveryCandidatePoolItem, payload: { status?: string; note?: string }) {
    await run("正在更新候选状态", async () => {
      await api.updateDiscoveryCandidate(item.id, payload);
      await loadProfiles(selectedProfileId, { syncFilters: false, preserveRefreshBanner: true });
      setMessage("候选已更新");
    });
  }

  async function batchUpdatePool(status: string) {
    if (selectedPoolIds.length === 0) {
      setMessage("请先勾选候选论文。");
      return;
    }
    await run("正在批量更新候选状态", async () => {
      const result = await api.batchUpdateDiscoveryCandidates({ candidateIds: selectedPoolIds, status });
      setSelectedPoolIds([]);
      await loadProfiles(selectedProfileId, { syncFilters: false, preserveRefreshBanner: true });
      setMessage(`已批量更新 ${result.updated} 篇候选`);
    });
  }

  // ── 模式 2：快速检索与一键转订阅 ──
  async function runQuickSearch() {
    const keyword = quickQuery.trim();
    const category = quickCategory.trim();
    const canSearchByCategory = Boolean(category && (quickSource === "auto" || quickSource === "arxiv"));
    if (!keyword && !canSearchByCategory) {
      setMessage("请输入外部论文检索关键词（或在 arXiv 来源下选择分类）。");
      return;
    }
    await run("正在检索外部学术库", async () => {
      const yearFrom = quickYearFrom.trim() ? Number(quickYearFrom) : undefined;
      const yearTo = quickYearTo.trim() ? Number(quickYearTo) : undefined;
      if ((yearFrom && !Number.isInteger(yearFrom)) || (yearTo && !Number.isInteger(yearTo))) {
        throw new Error("年份范围只能填写整数年份。");
      }
      if (yearFrom !== undefined && yearTo !== undefined && yearFrom > yearTo) {
        throw new Error("起始年份不能大于结束年份。");
      }
      const result = await api.searchDiscovery(
        keyword,
        quickSource,
        15,
        yearFrom,
        yearTo,
        canSearchByCategory ? category : undefined,
        quickSort
      );
      setQuickQuery(keyword);
      setQuickResult(result);
      setSelectedQuickKeys([]);
      setQuickBatchResult(null);
      const warning = result.errors?.length ? `，${result.errors.length} 个来源暂不可用` : "";
      setMessage(`检索完成：找到 ${result.total} 篇候选论文${warning}`);
    });
  }

  function subscribeFromQuickSearch() {
    const keyword = quickQuery.trim();
    const canUseCategory = quickSource === "auto" || quickSource === "arxiv";
    const category = canUseCategory ? quickCategory.trim() : "";
    if (keyword.length < 2 && !category) {
      setMessage("请先输入至少 2 个字符的检索关键词（或在 arXiv 来源下选择分类），再创建订阅。");
      return;
    }
    const defaultName = keyword || `arXiv ${category}`;
    promptAsk(
      {
        title: "订阅为长期研究方向",
        detail: "保存后将进入「方向订阅追更」，后续可随时一键刷新最新发表并跟踪阅读/忽略状态：",
        defaultValue: defaultName,
        placeholder: "例如 CIR 组合图像检索",
        confirmLabel: "创建订阅"
      },
      async (confirmedName) => {
        let payload: DiscoveryProfilePayload;
        try {
          const matchingSeed =
            quickResult &&
            quickResult.results.length > 0 &&
            quickResult.query === keyword &&
            quickResult.source === quickSource
              ? quickResult.results
              : undefined;
          payload = validateAndBuildPayload(
            {
              name: confirmedName,
              query: keyword,
              source: quickSource,
              arxivCategory: category,
              yearFrom: quickYearFrom,
              yearTo: quickYearTo,
              onlyOpenAccess: quickOnlyOpenAccess,
              onlyWithPdf: quickOnlyWithPdf,
              sort: quickSort,
              clearUnkept: false
            },
            matchingSeed ? { seedCandidates: matchingSeed } : undefined
          );
        } catch (error) {
          setMessage(error instanceof Error ? error.message : String(error));
          return;
        }
        await run("正在创建研究方向订阅", async () => {
          const created = await api.createDiscoveryProfile(payload);
          if (!payload.seedCandidates?.length) {
            try {
              const refreshed = await api.refreshDiscoveryProfile(created.id);
              setRefreshResult(refreshed);
            } catch {
              // 首次拉取失败不阻断订阅创建
            }
          }
          setEditorMode("closed");
          setViewMode("subscriptions");
          await loadProfiles(created.id, { syncFilters: true, preserveRefreshBanner: true });
          setMessage(`已订阅研究方向：${created.name}`);
        });
      }
    );
  }

  // ── 通用：PDF 检查、导出与导入 ──
  function applyPdfCheckResult(
    candidate: DiscoveryCandidate,
    result: DiscoveryPdfCheckResult,
    updatedCandidate?: DiscoveryCandidatePoolItem | null
  ) {
    const key = discoveryCandidateKey(candidate);
    setQuickResult((current) => {
      if (!current) {
        return current;
      }
      return {
        ...current,
        results: current.results.map((item) => (discoveryCandidateKey(item) === key ? { ...item, pdfCheck: result } : item))
      };
    });
    setPoolItems((current) =>
      current.map((item) => {
        if (updatedCandidate && item.id === updatedCandidate.id) {
          return updatedCandidate;
        }
        return discoveryCandidateKey(item) === key ? { ...item, pdfCheck: result } : item;
      })
    );
  }

  async function checkCandidatePdf(candidate: DiscoveryCandidate) {
    await run("正在检查 PDF 可获得性", async () => {
      const candidateId = "id" in candidate && typeof candidate.id === "number" ? candidate.id : undefined;
      const response = candidateId ? await api.checkDiscoveryCandidatePdf(candidateId) : await api.checkDiscoveryPdf(candidate);
      applyPdfCheckResult(candidate, response.result, response.candidate ?? null);
      setMessage(discoveryPdfCheckMessage(response.result));
    });
  }

  function exportCandidates(candidates: DiscoveryCandidate[], format: "markdown" | "csv", scope: "search" | "pool") {
    if (candidates.length === 0) {
      setMessage("当前没有可导出的候选论文。");
      return;
    }
    const exportedAt = new Date().toISOString();
    const filename = `discovery-${scope}-${exportedAt.slice(0, 10)}.${format === "markdown" ? "md" : "csv"}`;
    const content =
      format === "markdown"
        ? discoveryCandidatesToMarkdown(candidates, {
            title: scope === "pool" ? "候选论文池导出" : "外部论文发现结果导出",
            exportedAt,
            query: scope === "search" ? quickResult?.query : selectedProfile?.query
          })
        : discoveryCandidatesToCsv(candidates);
    downloadTextFile(filename, content, format === "markdown" ? "text/markdown;charset=utf-8" : "text/csv;charset=utf-8");
    setMessage(`已导出 ${candidates.length} 篇候选论文：${filename}`);
  }

  function markQuickResultsImported(updates: Array<{ key: string; paperId: number; title?: string }>) {
    if (updates.length === 0) {
      return;
    }
    const byKey = new Map(updates.map((item) => [item.key, item]));
    setQuickResult((current) => {
      if (!current) {
        return current;
      }
      return {
        ...current,
        results: current.results.map((candidate) => {
          const hit = byKey.get(discoveryCandidateKey(candidate));
          if (!hit) {
            return candidate;
          }
          return {
            ...candidate,
            existingPaperId: hit.paperId,
            existingPaperTitle: hit.title || candidate.title
          };
        })
      };
    });
  }

  async function importSingleCandidate(candidate: DiscoveryCandidate, downloadPdf = false) {
    await run(downloadPdf ? "正在导入候选论文并下载 PDF" : "正在导入候选论文", async () => {
      const candidateId = "id" in candidate && typeof candidate.id === "number" ? candidate.id : undefined;
      const result = await api.importDiscoveryCandidate(candidate, downloadPdf, candidateId, true);
      markQuickResultsImported([{ key: discoveryCandidateKey(candidate), paperId: result.paper.id, title: result.paper.title }]);
      if (candidateId) {
        await loadProfiles(selectedProfileId, { syncFilters: false, preserveRefreshBanner: true });
      }
      await onLibraryChanged(result.paper.id);
      await onOpenPaper(result.paper.id, result.paper.title);
      const pdfText = result.downloadedFile ? `，${discoveryDownloadedFileLabel(result.downloadedFile)}` : "";
      setMessage(`${result.created ? "已导入候选论文" : "文献已存在，已补全空字段"}：${result.paper.title}${pdfText}`);
    });
  }

  async function importSelectedFromPool(downloadPdf = false) {
    const candidates = selectedPoolItems.filter((item) => item.status !== "imported");
    if (candidates.length === 0) {
      setMessage("请选择尚未导入的候选论文。");
      return;
    }
    await run(downloadPdf ? "正在从候选池批量导入并下载 PDF" : "正在从候选池批量导入", async () => {
      const result = await api.importDiscoveryCandidatesBatch(
        candidates,
        downloadPdf,
        candidates.map((item) => item.id),
        true
      );
      setPoolBatchResult(result);
      setSelectedPoolIds([]);
      await loadProfiles(selectedProfileId, { syncFilters: false, preserveRefreshBanner: true });
      await onLibraryChanged();
      setMessage(`候选池批量导入完成：新建 ${result.created} 篇，已存在 ${result.existing} 篇，失败 ${result.failed} 篇`);
    });
  }

  async function importSelectedFromQuickSearch(downloadPdf = false) {
    const candidates = selectedDiscoveryCandidates(visibleQuickCandidates, selectedQuickKeys).filter(
      (item) => !item.existingPaperId
    );
    if (candidates.length === 0) {
      setMessage("请选择尚未在库中的候选论文。");
      return;
    }
    await run(downloadPdf ? "正在批量导入候选论文并下载 PDF" : "正在批量导入候选论文", async () => {
      const result = await api.importDiscoveryCandidatesBatch(candidates, downloadPdf, undefined, true);
      markQuickResultsImported(
        candidates
          .map((candidate, index) => ({ candidate, item: result.items[index] }))
          .filter(({ item }) => item && item.status !== "failed" && typeof item.paperId === "number")
          .map(({ candidate, item }) => ({
            key: discoveryCandidateKey(candidate),
            paperId: item.paperId as number,
            title: item.title
          }))
      );
      setQuickBatchResult(result);
      setSelectedQuickKeys([]);
      await onLibraryChanged();
      setMessage(`批量导入完成：新建 ${result.created} 篇，已存在 ${result.existing} 篇，失败 ${result.failed} 篇`);
    });
  }

  function renderBatchResultBanner(
    batch: DiscoveryBatchImportResult | null,
    onDismiss: () => void
  ) {
    if (!batch) {
      return null;
    }
    return (
      <div className="discovery-batch-result">
        <div className="discovery-batch-result-header">
          <span>
            批量结果：新建 {batch.created}，已存在 {batch.existing}，失败 {batch.failed}
          </span>
          <button className="text-button" type="button" onClick={onDismiss}>
            <X size={13} />
            收起明细
          </button>
        </div>
        <div className="discovery-batch-result-list">
          {batch.items.map((item, index) => (
            <article
              className={`discovery-batch-result-item ${discoveryBatchStatusClass(item.status)}`}
              key={`${item.paperId ?? "failed"}-${index}-${item.title}`}
            >
              <div className="discovery-batch-result-main">
                <strong>{item.title}</strong>
                <span>{discoveryBatchStatusLabel(item.status)}</span>
              </div>
              <p>{discoveryBatchResultDetail(item)}</p>
              <div className="discovery-batch-result-footer">
                <small>
                  {[
                    item.source ? discoverySourceLabel(item.source) : "",
                    item.downloadedFile ? discoveryDownloadedFileLabel(item.downloadedFile) : ""
                  ]
                    .filter(Boolean)
                    .join(" · ") || "未返回额外信息"}
                </small>
                {Boolean(item.downloadedFile?.sectionsCreated) && (
                  <span className="auto-section-badge">
                    <ListTree size={13} />
                    已自动解析 {item.downloadedFile?.sectionsCreated} 个章节
                  </span>
                )}
                {typeof item.paperId === "number" && (
                  <button
                    className="text-button discovery-batch-open"
                    type="button"
                    onClick={() => onOpenPaper(item.paperId as number, item.title).catch((err) => setMessage(err.message))}
                  >
                    <FileText size={13} />
                    打开文献
                  </button>
                )}
              </div>
            </article>
          ))}
        </div>
      </div>
    );
  }

  const profileCounts = selectedProfile?.counts ?? EMPTY_COUNTS;

  return (
    <section className={`discovery-home${viewMode === "ai" ? " discovery-home--ai" : ""}`}>
      <header className="discovery-toolbar">
        <div className="discovery-toolbar-left">
          <div className="discovery-title-block" title="支持「方向订阅追更」、「快速临时检索」与「AI 文献检索」">
            <Compass size={15} className="discovery-title-icon" />
            <h1>外部文献发现</h1>
          </div>
          <span className="discovery-toolbar-sep" aria-hidden="true" />
          <span className="discovery-toolbar-hint">
            {viewMode === "ai"
              ? "对话式扩展检索 · 自动生成规格化文献表"
              : viewMode === "subscriptions"
                ? "持续追踪研究方向 · 自动增量更新与状态记忆"
                : "即时多源学术检索 · 可一键转为长期订阅"}
          </span>
        </div>
        <div className="discovery-mode-switcher" role="tablist" aria-label="外部文献发现模式">
          <button
            role="tab"
            type="button"
            data-tour-id="discovery-profile"
            aria-selected={viewMode === "subscriptions"}
            className={`discovery-mode-tab ${viewMode === "subscriptions" ? "active" : ""}`}
            onClick={() => setViewMode("subscriptions")}
          >
            <Rss size={14} />
            <span>方向订阅追更</span>
            {profiles.length > 0 && (
              <em className={totalNewAcrossProfiles > 0 ? "has-new" : ""}>
                {totalNewAcrossProfiles > 0 ? `新 ${totalNewAcrossProfiles}` : `${profiles.length}`}
              </em>
            )}
          </button>
          <button
            role="tab"
            type="button"
            aria-selected={viewMode === "search"}
            className={`discovery-mode-tab ${viewMode === "search" ? "active" : ""}`}
            onClick={() => setViewMode("search")}
          >
            <Search size={14} />
            <span>快速临时检索</span>
          </button>
          <button
            role="tab"
            type="button"
            aria-selected={viewMode === "ai"}
            className={`discovery-mode-tab discovery-mode-tab--ai ${viewMode === "ai" ? "active" : ""}`}
            onClick={() => setViewMode("ai")}
          >
            <Sparkles size={14} />
            <span>AI 文献检索</span>
          </button>
        </div>
      </header>

      {viewMode === "ai" ? (
        <div className="discovery-ai-stage">
          <AiLiteratureSearchView
            pendingPapertableOpen={pendingPapertableOpen}
            onLibraryChanged={onLibraryChanged}
            onOpenPaper={onOpenPaper}
            setMessage={setMessage}
          />
        </div>
      ) : (
        <div className="discovery-scroll-stage">
          {viewMode === "subscriptions" ? (
            <section className="discovery-stage-section">
              <div className="discovery-surface-card">
                <div className="discovery-surface-head">
                  <div className="discovery-surface-title">
                    <h2>已订阅的研究方向</h2>
                    <small>arXiv · OpenAlex · Semantic Scholar · Crossref · 自动对比历史记录并保留收藏与忽略状态</small>
                  </div>
                  {profiles.length > 1 && (
                    <button
                      type="button"
                      className="secondary-action discovery-refresh-all-btn"
                      onClick={() => refreshAllProfiles().catch((err) => setMessage(err.message))}
                      disabled={busy}
                      title="并发拉取所有已保存研究方向的最新论文"
                    >
                      <RefreshCw size={14} />
                      <span>全部刷新</span>
                    </button>
                  )}
                </div>

                <div className="discovery-sub-strip">
                  <div className="discovery-sub-cards" role="listbox" aria-label="研究方向列表">
                    {orderedProfiles.map((profile) => {
                      const counts = profile.counts ?? EMPTY_COUNTS;
                      const active = profile.id === selectedProfileId && editorMode !== "create";
                      return (
                        <button
                          key={profile.id}
                          type="button"
                          role="option"
                          aria-selected={active}
                          className={`discovery-sub-card ${active ? "active" : ""}`}
                          onClick={() => selectProfileCard(profile)}
                        >
                          <div className="discovery-sub-card-top">
                            <strong>{profile.name}</strong>
                            <span className={`discovery-sub-badge ${counts.new > 0 ? "new" : ""}`}>
                              {counts.new > 0 ? `新 ${counts.new}` : counts.total > 0 ? `${counts.total} 篇` : "待刷新"}
                            </span>
                          </div>
                          <small>{profileConditionSummary(profile)}</small>
                        </button>
                      );
                    })}
                    <button
                      type="button"
                      className={`discovery-sub-add ${editorMode === "create" ? "active" : ""}`}
                      onClick={() => openCreateEditor()}
                      disabled={busy}
                    >
                      <Plus size={15} />
                      <span>新建订阅方向</span>
                    </button>
                  </div>
                </div>
              </div>

          {editorMode !== "closed" && (
            <div className="discovery-editor-card">
              <div className="discovery-editor-header">
                <div>
                  <strong>{editorMode === "create" ? "新建研究方向订阅" : `编辑订阅条件：${selectedProfile?.name ?? ""}`}</strong>
                  <small>
                    {editorMode === "create"
                      ? "按从上到下填好检索条件，创建后会自动为你拉取第一批最新候选论文。"
                      : "修改关键词或筛选范围后，可一键重新拉取最新论文。"}
                  </small>
                </div>
                {profiles.length > 0 && (
                  <button type="button" className="text-button" onClick={() => setEditorMode("closed")}>
                    <X size={14} />
                    收起
                  </button>
                )}
              </div>

              <div className="discovery-editor-grid">
                <label className="discovery-editor-field wide">
                  <span>检索关键词</span>
                  <input
                    value={draft.query}
                    onChange={(event) => updateDraftField("query", event.target.value)}
                    placeholder='例如 composed image retrieval，或 arXiv 语法 ti:"composed image" AND cat:cs.CV'
                  />
                </label>
                <label className="discovery-editor-field">
                  <span>方向名称（选填）</span>
                  <input
                    value={draft.name}
                    onChange={(event) => updateDraftField("name", event.target.value)}
                    placeholder="留空自动使用关键词命名，如 CIR 图像检索"
                  />
                </label>
              </div>

              <div className="discovery-editor-filters">
                <label>
                  <span>数据源</span>
                  <select
                    className="source-filter"
                    value={draft.source}
                    onChange={(event) => updateDraftField("source", event.target.value)}
                  >
                    <option value="auto">全部来源</option>
                    <option value="arxiv">arXiv 最新</option>
                    <option value="openalex">OpenAlex</option>
                    <option value="semantic_scholar">Semantic Scholar</option>
                    <option value="crossref">Crossref</option>
                  </select>
                </label>
                <label>
                  <span>arXiv 分类</span>
                  <select
                    className="source-filter"
                    value={draft.arxivCategory}
                    disabled={draft.source !== "auto" && draft.source !== "arxiv"}
                    onChange={(event) => updateDraftField("arxivCategory", event.target.value)}
                  >
                    {ARXIV_CATEGORY_OPTIONS.map((option) => (
                      <option key={option.value || "all"} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  <span>年份范围</span>
                  <div className="discovery-year-range">
                    <input
                      value={draft.yearFrom}
                      onChange={(event) => updateDraftField("yearFrom", event.target.value.replace(/\D/g, "").slice(0, 4))}
                      placeholder="起始年"
                      inputMode="numeric"
                    />
                    <span>-</span>
                    <input
                      value={draft.yearTo}
                      onChange={(event) => updateDraftField("yearTo", event.target.value.replace(/\D/g, "").slice(0, 4))}
                      placeholder="结束年"
                      inputMode="numeric"
                    />
                  </div>
                </label>
                <label>
                  <span>默认排序</span>
                  <select
                    className="source-filter"
                    value={draft.sort}
                    onChange={(event) => updateDraftField("sort", event.target.value as DiscoverySort)}
                  >
                    <option value="submitted-desc">最新提交优先</option>
                    <option value="relevance">相关性</option>
                    <option value="year-desc">年份优先</option>
                    <option value="citations-desc">引用优先</option>
                  </select>
                </label>
              </div>

              <div className="discovery-editor-footer">
                <div className="discovery-editor-toggles">
                  <label className="inline-toggle">
                    <input
                      type="checkbox"
                      checked={draft.onlyOpenAccess}
                      onChange={(event) => updateDraftField("onlyOpenAccess", event.target.checked)}
                    />
                    只看开放获取
                  </label>
                  <label className="inline-toggle">
                    <input
                      type="checkbox"
                      checked={draft.onlyWithPdf}
                      onChange={(event) => updateDraftField("onlyWithPdf", event.target.checked)}
                    />
                    只看可下载 PDF
                  </label>
                  {editorMode === "edit" && (
                    <label className="inline-toggle warning-toggle" title="删除旧的「新候选」与「已忽略」记录，保留「已收藏」与「已导入」论文">
                      <input
                        type="checkbox"
                        checked={draft.clearUnkept}
                        onChange={(event) => updateDraftField("clearUnkept", event.target.checked)}
                      />
                      保存时清理旧的未收藏/未导入候选
                    </label>
                  )}
                </div>

                <div className="discovery-editor-actions">
                  {profiles.length > 0 && (
                    <button type="button" className="text-button" onClick={() => setEditorMode("closed")} disabled={busy}>
                      取消
                    </button>
                  )}
                  {editorMode === "create" ? (
                    <button
                      type="button"
                      className="primary-action"
                      onClick={() => submitCreateProfile(true).catch((err) => setMessage(err.message))}
                      disabled={busy}
                    >
                      <RefreshCw size={14} />
                      创建并拉取最新论文
                    </button>
                  ) : (
                    <>
                      <button
                        type="button"
                        className="secondary-action"
                        onClick={() => submitUpdateProfile(false).catch((err) => setMessage(err.message))}
                        disabled={busy}
                      >
                        <Save size={14} />
                        仅保存条件
                      </button>
                      <button
                        type="button"
                        className="primary-action"
                        onClick={() => submitUpdateProfile(true).catch((err) => setMessage(err.message))}
                        disabled={busy}
                      >
                        <RefreshCw size={14} />
                        保存并重新拉取
                      </button>
                    </>
                  )}
                </div>
              </div>
            </div>
          )}

          {selectedProfile && (
            <div className="discovery-pool-panel">
              <div className="discovery-active-profile-bar">
                <div className="discovery-active-profile-info">
                  <div className="discovery-active-profile-title">
                    <strong>{selectedProfile.name}</strong>
                    <small>
                      候选池共 {profileCounts.total} 篇（新 {profileCounts.new} · 收藏 {profileCounts.saved} · 已导入 {profileCounts.imported}）
                    </small>
                  </div>
                  <div className="discovery-profile-meta">
                    <span>{selectedProfile.source === "arxiv" ? "arXiv 最新追踪" : discoverySourceLabel(selectedProfile.source)}</span>
                    {effectiveProfileQuery(selectedProfile) && <span>关键词：{effectiveProfileQuery(selectedProfile)}</span>}
                    {selectedProfile.arxivCategory && <span>分类：{selectedProfile.arxivCategory}</span>}
                    {(selectedProfile.yearFrom || selectedProfile.yearTo) && (
                      <span>
                        年份：{selectedProfile.yearFrom ?? "不限"}-{selectedProfile.yearTo ?? "至今"}
                      </span>
                    )}
                    {selectedProfile.onlyOpenAccess && <span>仅开放获取</span>}
                    {selectedProfile.onlyWithPdf && <span>仅可下载 PDF</span>}
                    <span>
                      {selectedProfile.lastRefreshedAt ? `上次刷新 ${dateTimeLabel(selectedProfile.lastRefreshedAt)}` : "尚未刷新"}
                    </span>
                  </div>
                </div>
                <div className="discovery-profile-actions">
                  <button
                    className="secondary-action"
                    type="button"
                    onClick={openEditEditor}
                    disabled={busy}
                  >
                    <Edit3 size={14} />
                    编辑条件
                  </button>
                  {profileCounts.new + profileCounts.ignored > 0 && (
                    <button
                      className="text-button"
                      type="button"
                      onClick={handleClearUnkeptCandidates}
                      disabled={busy}
                      title="清理未收藏与未导入的旧候选，保留已收藏和已导入记录"
                    >
                      <Eraser size={14} />
                      清理旧候选
                    </button>
                  )}
                  <button
                    className="text-button danger-text"
                    type="button"
                    onClick={handleDeleteSelectedProfile}
                    disabled={busy}
                  >
                    <Trash2 size={14} />
                    删除方向
                  </button>
                  <button
                    className="primary-action"
                    type="button"
                    onClick={() => refreshSelectedProfile().catch((err) => setMessage(err.message))}
                    disabled={busy}
                  >
                    <RefreshCw size={14} />
                    刷新最新
                  </button>
                </div>
              </div>

              {refreshResult && refreshResult.profileId === selectedProfile.id && (
                <div className="discovery-refresh-summary">
                  <span>刷新于 {dateTimeLabel(refreshResult.refreshedAt)}</span>
                  <span>新增 {refreshResult.newCount}</span>
                  <span>更新 {refreshResult.updatedCount}</span>
                  <span>已见 {refreshResult.seenCount}</span>
                  {refreshResult.errors?.length ? <span className="danger">{refreshResult.errors.length} 个来源失败</span> : null}
                </div>
              )}

              {renderBatchResultBanner(poolBatchResult, () => setPoolBatchResult(null))}

              <div className="discovery-pool-toolbar">
                <div className="segmented-control">
                  {(
                    [
                      ["all", `全部 (${profileCounts.total})`],
                      ["new", `新候选 (${profileCounts.new})`],
                      ["saved", `已收藏 (${profileCounts.saved})`],
                      ["ignored", `已忽略 (${profileCounts.ignored})`],
                      ["imported", `已导入 (${profileCounts.imported})`]
                    ] as const
                  ).map(([value, label]) => (
                    <button
                      className={poolStatus === value ? "selected" : ""}
                      key={value}
                      type="button"
                      onClick={() => setPoolStatus(value)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <label className="discovery-pool-filter-input">
                  <Search size={14} />
                  <input
                    value={poolFilterQuery}
                    onChange={(event) => setPoolFilterQuery(event.target.value)}
                    placeholder="在候选池内搜标题/作者/备注"
                  />
                </label>
                <label className="inline-toggle">
                  <input
                    type="checkbox"
                    checked={poolHideIgnored}
                    onChange={(event) => setPoolHideIgnored(event.target.checked)}
                  />
                  隐藏已忽略
                </label>
              </div>

              <div className="discovery-pool-batch-bar">
                <span>
                  当前显示 {visiblePoolItems.length} 篇 · 已勾选 {selectedPoolIds.length} 篇
                </span>
                <div className="discovery-pool-actions">
                  <button
                    className="text-button"
                    type="button"
                    onClick={() =>
                      setSelectedPoolIds(visiblePoolItems.filter((item) => item.status !== "imported").map((item) => item.id))
                    }
                    disabled={visiblePoolItems.length === 0}
                  >
                    全选可导入
                  </button>
                  {selectedPoolIds.length > 0 && (
                    <button className="text-button" type="button" onClick={() => setSelectedPoolIds([])}>
                      清空选择
                    </button>
                  )}
                  <button
                    className="text-button"
                    type="button"
                    onClick={() => batchUpdatePool("saved").catch((err) => setMessage(err.message))}
                    disabled={busy || selectedPoolIds.length === 0}
                  >
                    收藏
                  </button>
                  <button
                    className="text-button"
                    type="button"
                    onClick={() => batchUpdatePool("ignored").catch((err) => setMessage(err.message))}
                    disabled={busy || selectedPoolIds.length === 0}
                  >
                    忽略
                  </button>
                  <button
                    className="text-button"
                    type="button"
                    onClick={() => exportCandidates(visiblePoolItems, "markdown", "pool")}
                    disabled={visiblePoolItems.length === 0}
                  >
                    <Download size={13} />
                    导出 MD
                  </button>
                  <button
                    className="text-button"
                    type="button"
                    onClick={() => exportCandidates(visiblePoolItems, "csv", "pool")}
                    disabled={visiblePoolItems.length === 0}
                  >
                    <Download size={13} />
                    导出 CSV
                  </button>
                  <button
                    className="secondary-action"
                    type="button"
                    onClick={() => importSelectedFromPool(false).catch((err) => setMessage(err.message))}
                    disabled={busy || selectedPoolIds.length === 0}
                  >
                    <FilePlus2 size={14} />
                    导入
                  </button>
                  <button
                    className="secondary-action"
                    type="button"
                    onClick={() => importSelectedFromPool(true).catch((err) => setMessage(err.message))}
                    disabled={busy || selectedPoolIds.length === 0 || selectedPoolWithPdf === 0}
                  >
                    <Download size={14} />
                    导入+PDF
                  </button>
                </div>
              </div>

              {visiblePoolItems.length === 0 ? (
                <div className="paper-list-empty">
                  <Search size={22} />
                  <span>
                    {poolItems.length === 0
                      ? "当前筛选下暂无候选论文，点击右上角“刷新最新”拉取该方向最新发表。"
                      : "没有匹配池内筛选词的候选论文。"}
                  </span>
                </div>
              ) : (
                <div className="discovery-pool-list">
                  {visiblePoolItems.map((item) => (
                    <article className={`discovery-card discovery-pool-card status-${item.status}`} key={item.id}>
                      <label className="discovery-select" title="选择后可批量操作">
                        <input
                          type="checkbox"
                          checked={selectedPoolIds.includes(item.id)}
                          onChange={(event) =>
                            setSelectedPoolIds((current) =>
                              event.target.checked ? Array.from(new Set([...current, item.id])) : current.filter((id) => id !== item.id)
                            )
                          }
                        />
                      </label>
                      <div className="discovery-card-main">
                        <div>
                          <span className={`discovery-status-pill status-${item.status}`}>
                            {discoveryCandidateStatusLabel(item.status)}
                          </span>
                          <span className="discovery-source">{discoverySourceLabel(item.source)}</span>
                          {item.isOpenAccess && <span className="discovery-badge">Open Access</span>}
                          {item.status === "new" && <span className="discovery-badge new">新</span>}
                        </div>
                        <h3>{item.title}</h3>
                        <p>{discoveryAuthorsPreview(item.authors)}</p>
                        <small>
                          {[
                            item.year,
                            item.venue,
                            item.submittedAt ? `提交 ${item.submittedAt.slice(0, 10)}` : "",
                            item.doi ? `DOI ${item.doi}` : "",
                            item.arxiv_id ? `arXiv ${item.arxiv_id}` : "",
                            item.categories?.length ? item.categories.slice(0, 3).join(", ") : "",
                            `首次 ${dateTimeLabel(item.firstSeenAt)}`,
                            `最近 ${dateTimeLabel(item.lastSeenAt)}`
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </small>
                        {item.comment && <p className="discovery-comment">arXiv comment：{item.comment}</p>}
                        {item.note && <p className="discovery-note">备注：{item.note}</p>}
                        {item.abstract && <p className="discovery-abstract">{item.abstract}</p>}
                      </div>
                      <div className="discovery-card-actions">
                        <div className="discovery-action-group">
                          {item.url && (
                            <a className="text-button" href={item.url} target="_blank" rel="noreferrer">
                              <Link2 size={14} />
                              来源
                            </a>
                          )}
                          {item.pdfUrl && (
                            <a className="text-button" href={item.pdfUrl} target="_blank" rel="noreferrer">
                              <FileText size={14} />
                              PDF
                            </a>
                          )}
                          <span
                            className={`discovery-pdf-status status-${item.pdfCheck?.status ?? (item.pdfUrl ? "unchecked" : "missing")}`}
                            title={item.pdfCheck?.message ?? (item.pdfUrl ? "尚未检查 PDF 可获得性" : "候选没有提供 PDF 链接")}
                          >
                            {discoveryPdfCheckLabel(item.pdfCheck, Boolean(item.pdfUrl))}
                          </span>
                          <button
                            className="text-button"
                            type="button"
                            onClick={() => checkCandidatePdf(item).catch((err) => setMessage(err.message))}
                            disabled={busy}
                          >
                            <FileCheck2 size={14} />
                            检查 PDF
                          </button>
                        </div>
                        <div className="discovery-action-group">
                          <button
                            className="text-button"
                            type="button"
                            onClick={() =>
                              updatePoolItem(item, { status: item.status === "saved" ? "new" : "saved" }).catch((err) =>
                                setMessage(err.message)
                              )
                            }
                          >
                            {item.status === "saved" ? "取消收藏" : "收藏"}
                          </button>
                          <button
                            className="text-button"
                            type="button"
                            onClick={() =>
                              updatePoolItem(item, { status: item.status === "ignored" ? "new" : "ignored" }).catch((err) =>
                                setMessage(err.message)
                              )
                            }
                          >
                            {item.status === "ignored" ? "恢复" : "忽略"}
                          </button>
                          <button
                            className="text-button"
                            type="button"
                            onClick={() => {
                              promptAsk(
                                {
                                  title: "编辑候选备注",
                                  detail: item.title,
                                  defaultValue: item.note || "",
                                  placeholder: "输入阅读备注或筛选理由（留空可清除备注）",
                                  confirmLabel: "保存备注",
                                  allowEmpty: true
                                },
                                (note) => updatePoolItem(item, { note })
                              );
                            }}
                          >
                            备注
                          </button>
                        </div>
                        <div className="discovery-action-group primary-group">
                          {item.status === "imported" && item.paperId ? (
                            <button
                              className="secondary-action"
                              type="button"
                              onClick={() => onOpenPaper(item.paperId as number, item.title).catch((err) => setMessage(err.message))}
                              disabled={busy}
                            >
                              <FileText size={14} />
                              打开
                            </button>
                          ) : (
                            <>
                              <button
                                className="secondary-action"
                                type="button"
                                onClick={() => importSingleCandidate(item, false).catch((err) => setMessage(err.message))}
                                disabled={busy}
                              >
                                <FilePlus2 size={14} />
                                导入
                              </button>
                              {(item.pdfUrl || item.arxiv_id) && (
                                <button
                                  className="primary-action"
                                  type="button"
                                  onClick={() => importSingleCandidate(item, true).catch((err) => setMessage(err.message))}
                                  disabled={busy}
                                >
                                  <Download size={14} />
                                  导入+PDF
                                </button>
                              )}
                            </>
                          )}
                        </div>
                      </div>
                    </article>
                  ))}
                </div>
              )}
            </div>
          )}
            </section>
          ) : (
            <section className="discovery-stage-section">
              <div className="discovery-surface-card">
                <div className="discovery-surface-head">
                  <div className="discovery-surface-title">
                    <h2>快速外部检索</h2>
                    <small>即时搜索外部学术库，不会改动已保存的订阅方向；搜到满意的条件可一键转为长期订阅</small>
                  </div>
                </div>

          <div className="discovery-search-row" data-tour-id="discovery-search">
            <label className="search-box">
              <Search size={16} />
              <input
                value={quickQuery}
                onChange={(event) => {
                  setQuickQuery(event.target.value);
                  setQuickResult(null);
                  setSelectedQuickKeys([]);
                  setQuickBatchResult(null);
                }}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    void runQuickSearch();
                  }
                }}
                placeholder="输入研究方向、关键词或论文标题"
                title='arXiv 可使用原生检索语法，例如 ti:"object retrieval" AND cat:cs.CV，au:"Yann LeCun"'
              />
            </label>
            <select
              className="source-filter"
              value={quickSource}
              onChange={(event) => {
                setQuickSource(event.target.value);
                setQuickResult(null);
              }}
              title="选择外部检索来源"
            >
              <option value="auto">全部来源</option>
              <option value="arxiv">arXiv 最新</option>
              <option value="openalex">OpenAlex</option>
              <option value="semantic_scholar">Semantic Scholar</option>
              <option value="crossref">Crossref</option>
            </select>
            <select
              className="source-filter"
              value={quickCategory}
              disabled={quickSource !== "auto" && quickSource !== "arxiv"}
              onChange={(event) => {
                setQuickCategory(event.target.value);
                setQuickResult(null);
              }}
              title={
                quickSource === "auto" || quickSource === "arxiv"
                  ? "选择 arXiv 分类；可不输入关键词直接查看该分类最新论文"
                  : "arXiv 分类仅在来源为「全部来源」或「arXiv 最新」时生效"
              }
            >
              {ARXIV_CATEGORY_OPTIONS.map((option) => (
                <option key={option.value || "all"} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
            <div className="discovery-year-range" title="按发表年份筛选外部候选">
              <input
                value={quickYearFrom}
                onChange={(event) => {
                  setQuickYearFrom(event.target.value.replace(/\D/g, "").slice(0, 4));
                  setQuickResult(null);
                }}
                placeholder="起始年"
                inputMode="numeric"
              />
              <span>-</span>
              <input
                value={quickYearTo}
                onChange={(event) => {
                  setQuickYearTo(event.target.value.replace(/\D/g, "").slice(0, 4));
                  setQuickResult(null);
                }}
                placeholder="结束年"
                inputMode="numeric"
              />
            </div>
            <button
              className="primary-action"
              type="button"
              onClick={() => runQuickSearch().catch((err) => setMessage(err.message))}
              disabled={busy || (!quickQuery.trim() && !(quickCategory && (quickSource === "auto" || quickSource === "arxiv")))}
            >
              <CloudDownload size={15} />
              检索候选
            </button>
          </div>

          <div className="discovery-filter-toolbar" data-tour-id="discovery-filters">
            <label>
              <span>排序</span>
              <select
                className="source-filter"
                value={quickSort}
                onChange={(event) => setQuickSort(event.target.value as DiscoverySort)}
              >
                <option value="submitted-desc">最新提交优先</option>
                <option value="relevance">相关性</option>
                <option value="year-desc">年份优先</option>
                <option value="citations-desc">引用优先</option>
              </select>
            </label>
            <label className="inline-toggle">
              <input
                type="checkbox"
                checked={quickOnlyOpenAccess}
                onChange={(event) => setQuickOnlyOpenAccess(event.target.checked)}
              />
              只看开放获取
            </label>
            <label className="inline-toggle">
              <input
                type="checkbox"
                checked={quickOnlyWithPdf}
                onChange={(event) => setQuickOnlyWithPdf(event.target.checked)}
              />
              只看可下载 PDF
            </label>
            <label className="inline-toggle">
              <input
                type="checkbox"
                checked={quickHideExisting}
                onChange={(event) => setQuickHideExisting(event.target.checked)}
              />
              隐藏已在库中
            </label>
            <button
              type="button"
              className="secondary-action discovery-subscribe-quick-btn"
              onClick={subscribeFromQuickSearch}
              disabled={busy || (quickQuery.trim().length < 2 && !(quickCategory && (quickSource === "auto" || quickSource === "arxiv")))}
              title="将当前检索条件保存为研究方向，持续追更最新论文"
            >
              <BookmarkPlus size={14} />
              订阅此检索条件
            </button>
          </div>
              </div>

          {quickResult ? (
            <div className="discovery-results">
              <div className="discovery-summary">
                <span>
                  “{quickResult.query || quickResult.arxivCategory}” · {quickResult.total} 篇候选 · {discoverySourceLabel(quickResult.source)}
                  {quickResult.arxivCategory ? ` · ${quickResult.arxivCategory}` : ""}
                  {`（当前显示 ${visibleQuickCandidates.length} 篇）`}
                </span>
                <div className="discovery-summary-actions">
                  <button
                    className="text-button"
                    type="button"
                    onClick={() => exportCandidates(visibleQuickCandidates, "markdown", "search")}
                    disabled={visibleQuickCandidates.length === 0}
                  >
                    <Download size={13} />
                    导出 MD
                  </button>
                  <button
                    className="text-button"
                    type="button"
                    onClick={() => exportCandidates(visibleQuickCandidates, "csv", "search")}
                    disabled={visibleQuickCandidates.length === 0}
                  >
                    <Download size={13} />
                    导出 CSV
                  </button>
                  <button
                    className="text-button"
                    type="button"
                    onClick={() => {
                      setQuickResult(null);
                      setSelectedQuickKeys([]);
                      setQuickBatchResult(null);
                    }}
                  >
                    <X size={13} />
                    清空结果
                  </button>
                </div>
              </div>

              {quickResult.errors && quickResult.errors.length > 0 && (
                <div className="discovery-error-list">
                  {quickResult.errors.map((error) => (
                    <span key={`${error.source}-${error.message}`}>
                      {discoverySourceLabel(error.source)}：{error.message}
                    </span>
                  ))}
                </div>
              )}

              {visibleQuickCandidates.length > 0 && (
                <div className="discovery-batch-toolbar">
                  <span>
                    已选 {selectedQuickKeys.length} 篇 · 可批量导入 {selectedQuickStats.visibleNew} 篇新候选
                  </span>
                  <div>
                    <button
                      className="text-button"
                      type="button"
                      onClick={() =>
                        setSelectedQuickKeys(
                          visibleQuickCandidates.filter((item) => !item.existingPaperId).map(discoveryCandidateKey)
                        )
                      }
                    >
                      全选新候选
                    </button>
                    <button
                      className="text-button"
                      type="button"
                      onClick={() => setSelectedQuickKeys([])}
                      disabled={selectedQuickKeys.length === 0}
                    >
                      清空
                    </button>
                    <button
                      className="secondary-action"
                      type="button"
                      onClick={() => importSelectedFromQuickSearch(false).catch((err) => setMessage(err.message))}
                      disabled={busy || selectedQuickKeys.length === 0}
                    >
                      <FilePlus2 size={14} />
                      导入已选
                    </button>
                    <button
                      className="secondary-action"
                      type="button"
                      onClick={() => importSelectedFromQuickSearch(true).catch((err) => setMessage(err.message))}
                      disabled={busy || selectedQuickKeys.length === 0 || selectedQuickStats.selectedWithPdf === 0}
                    >
                      <Download size={14} />
                      导入+PDF
                    </button>
                  </div>
                </div>
              )}

              {renderBatchResultBanner(quickBatchResult, () => setQuickBatchResult(null))}

              {visibleQuickCandidates.length === 0 ? (
                <div className="paper-list-empty">
                  <Search size={22} />
                  <span>{quickResult.results.length === 0 ? "没有找到外部候选论文" : "当前筛选条件下没有可显示候选"}</span>
                </div>
              ) : (
                <div className="discovery-result-list">
                  {visibleQuickCandidates.map((item, index) => (
                    <article
                      className="discovery-card"
                      key={`${item.source}-${item.externalId ?? item.doi ?? item.title}-${index}`}
                    >
                      <label className="discovery-select" title={item.existingPaperId ? "该候选已在本地库中" : "选择后可批量导入"}>
                        <input
                          type="checkbox"
                          checked={selectedQuickKeys.includes(discoveryCandidateKey(item))}
                          disabled={Boolean(item.existingPaperId)}
                          onChange={(event) => {
                            const key = discoveryCandidateKey(item);
                            setSelectedQuickKeys((current) =>
                              event.target.checked ? Array.from(new Set([...current, key])) : current.filter((value) => value !== key)
                            );
                          }}
                        />
                      </label>
                      <div className="discovery-card-main">
                        <div>
                          <span className="discovery-source">{discoverySourceLabel(item.source)}</span>
                          {item.isOpenAccess && <span className="discovery-badge">Open Access</span>}
                          {item.existingPaperId && <span className="discovery-badge existing">已在库中</span>}
                        </div>
                        <h3>{item.title}</h3>
                        <p>{discoveryAuthorsPreview(item.authors)}</p>
                        <small>
                          {[
                            item.year,
                            item.venue,
                            item.submittedAt ? `提交 ${item.submittedAt.slice(0, 10)}` : "",
                            item.doi ? `DOI ${item.doi}` : "",
                            item.arxiv_id ? `arXiv ${item.arxiv_id}` : "",
                            item.categories?.length ? item.categories.slice(0, 3).join(", ") : "",
                            typeof item.citationCount === "number" ? `${item.citationCount} 引用` : ""
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </small>
                        {item.comment && <p className="discovery-comment">arXiv comment：{item.comment}</p>}
                        {item.abstract && <p className="discovery-abstract">{item.abstract}</p>}
                      </div>
                      <div className="discovery-card-actions">
                        <div className="discovery-action-group">
                          {item.url && (
                            <a className="text-button" href={item.url} target="_blank" rel="noreferrer">
                              <Link2 size={14} />
                              来源
                            </a>
                          )}
                          {item.pdfUrl && (
                            <a className="text-button" href={item.pdfUrl} target="_blank" rel="noreferrer">
                              <FileText size={14} />
                              PDF
                            </a>
                          )}
                          <span
                            className={`discovery-pdf-status status-${item.pdfCheck?.status ?? (item.pdfUrl ? "unchecked" : "missing")}`}
                            title={item.pdfCheck?.message ?? (item.pdfUrl ? "尚未检查 PDF 可获得性" : "候选没有提供 PDF 链接")}
                          >
                            {discoveryPdfCheckLabel(item.pdfCheck, Boolean(item.pdfUrl))}
                          </span>
                          <button
                            className="text-button"
                            type="button"
                            onClick={() => checkCandidatePdf(item).catch((err) => setMessage(err.message))}
                            disabled={busy}
                          >
                            <FileCheck2 size={14} />
                            检查 PDF
                          </button>
                        </div>
                        <div className="discovery-action-group primary-group">
                          <button
                            className="secondary-action"
                            type="button"
                            disabled={busy}
                            onClick={() =>
                              item.existingPaperId
                                ? onOpenPaper(item.existingPaperId, item.existingPaperTitle || item.title).catch((err) =>
                                    setMessage(err.message)
                                  )
                                : importSingleCandidate(item, false).catch((err) => setMessage(err.message))
                            }
                          >
                            <FilePlus2 size={14} />
                            {item.existingPaperId ? "打开已在库文献" : "导入元数据"}
                          </button>
                          {(item.pdfUrl || item.arxiv_id) && !item.existingPaperId && (
                            <button
                              className="primary-action"
                              type="button"
                              disabled={busy}
                              onClick={() => importSingleCandidate(item, true).catch((err) => setMessage(err.message))}
                            >
                              <Download size={14} />
                              导入+PDF
                            </button>
                          )}
                        </div>
                      </div>
                    </article>
                  ))}
                </div>
              )}
            </div>
          ) : (
            <div className="paper-list-empty">
              <Search size={22} />
              <span>输入关键词或选择 arXiv 分类后点击“检索候选”；若需长期跟踪某领域，可点击“订阅此检索条件”。</span>
            </div>
          )}
            </section>
          )}
        </div>
      )}
    </section>
  );
}
