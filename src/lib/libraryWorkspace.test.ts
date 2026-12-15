import { describe, expect, it } from "vitest";
import {
  filterFacetOptions,
  mergedStatusFacets,
  paperFileBadgeInfo,
  sortLibraryPapers,
  toggleStringItem
} from "./libraryWorkspace";
import type { Paper, PaperFacets } from "../types";

const basePaper: Paper = {
  id: 1,
  title: "Beta Paper",
  authors: [{ name: "Alice" }],
  year: "2024",
  source: "local",
  read_status: "unread",
  tags: ["RAG"],
  collections: ["Survey"],
  annotation_count: 2,
  file_count: 1,
  available_file_count: 1,
  remote_file_count: 0,
  missing_file_count: 0
};

describe("libraryWorkspace helpers", () => {
  it("sorts papers cleanly across year, title, and annotations without mutating input", () => {
    const papers: Paper[] = [
      { ...basePaper, id: 1, title: "Zeta", year: "2022", annotation_count: 1 },
      { ...basePaper, id: 2, title: "Alpha", year: "2026", annotation_count: 5 },
      { ...basePaper, id: 3, title: "Mid", year: "", annotation_count: 3 }
    ];

    expect(sortLibraryPapers(papers, "updated-desc").map((p) => p.id)).toEqual([1, 2, 3]);
    expect(sortLibraryPapers(papers, "year-desc").map((p) => p.id)).toEqual([2, 1, 3]);
    expect(sortLibraryPapers(papers, "year-asc").map((p) => p.id)).toEqual([1, 2, 3]);
    expect(sortLibraryPapers(papers, "title-asc").map((p) => p.title)).toEqual(["Alpha", "Mid", "Zeta"]);
    expect(sortLibraryPapers(papers, "annotations-desc").map((p) => p.id)).toEqual([2, 3, 1]);
  });

  it("derives unified file badge tone and label", () => {
    expect(paperFileBadgeInfo(basePaper)).toMatchObject({ fileLabel: "1 PDF", tone: "available", showRemoteDownload: false });
    expect(
      paperFileBadgeInfo({ ...basePaper, available_file_count: 0, remote_file_count: 1 })
    ).toMatchObject({ fileLabel: "1 云端未下载", tone: "remote", showRemoteDownload: true });
    expect(
      paperFileBadgeInfo({ ...basePaper, available_file_count: 0, missing_file_count: 2 })
    ).toMatchObject({ fileLabel: "2 文件丢失", tone: "missing", showRemoteDownload: false });
    expect(
      paperFileBadgeInfo({ ...basePaper, file_count: 0, available_file_count: 0 })
    ).toMatchObject({ fileLabel: "无 PDF", tone: "empty", showRemoteDownload: false });
  });

  it("merges canonical read statuses with facet counts and toggles string items case-insensitively", () => {
    const facets: PaperFacets = {
      sources: [],
      readStatuses: [{ value: "reading", count: 4 }],
      years: [],
      tags: [
        { value: "RAG", count: 3 },
        { value: "Agent", count: 2 }
      ],
      collections: []
    };

    const merged = mergedStatusFacets(facets);
    expect(merged.map((item) => [item.value, item.count])).toEqual([
      ["unread", 0],
      ["skimming", 0],
      ["reading", 4],
      ["read", 0],
      ["reported", 0]
    ]);
    expect(filterFacetOptions(facets.tags, "ag").map((item) => item.value)).toEqual(["RAG", "Agent"]);
    expect(toggleStringItem(["Survey", "Agents"], "survey")).toEqual(["Agents"]);
    expect(toggleStringItem(["Survey"], "Benchmark")).toEqual(["Survey", "Benchmark"]);
  });
});
