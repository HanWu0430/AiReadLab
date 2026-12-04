import { CheckCircle2, Loader2, X } from "lucide-react";
import { KNOWLEDGE_QA_PROGRESS_STEPS } from "../constants";
import type { KnowledgeQaProgress } from "../ui-types";
import { knowledgeChunkTypeLabel } from "../lib/utils";

export function KnowledgeQaProgressToast({ progress }: { progress: KnowledgeQaProgress }) {
  const currentStep = KNOWLEDGE_QA_PROGRESS_STEPS[Math.min(progress.stage, KNOWLEDGE_QA_PROGRESS_STEPS.length - 1)];
  const completedText = progress.completed
    ? `已整理 ${progress.evidenceCount ?? 0} 条证据${progress.warning ? "，有语义检索提示" : ""}`
    : progress.error
      ? "执行失败，请查看错误提示后调整问题或索引状态。"
      : currentStep.detail;
  return (
    <div className={`knowledge-progress-toast-content ${progress.completed ? "done" : progress.error ? "error" : ""}`}>
      <div className="knowledge-progress-toast-heading">
        {progress.completed ? <CheckCircle2 size={15} /> : progress.error ? <X size={15} /> : <Loader2 className="spin" size={15} />}
        <strong>{progress.completed ? "全库问答完成" : progress.error ? "全库问答失败" : "正在进行全库问答"}</strong>
        <span>{knowledgeChunkTypeLabel(progress.sourceType)}</span>
      </div>
      <p>
        <span>{currentStep.label}</span>
        {completedText}
      </p>
      <small>{progress.question}</small>
      <div className="knowledge-progress-steps" aria-hidden="true">
        {KNOWLEDGE_QA_PROGRESS_STEPS.map((step, index) => (
          <i
            className={index < progress.stage || progress.completed ? "done" : index === progress.stage ? "active" : ""}
            key={step.label}
          />
        ))}
      </div>
    </div>
  );
}
