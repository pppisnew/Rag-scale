import { useEffect, useMemo, useState } from "react";
import { Loader2, Save, X } from "lucide-react";
import { apiPost, apiPut } from "../lib/api";
import type { QaItem } from "../lib/types";
import { Button } from "./ui/Button";
import { Select } from "./ui/Select";

interface QaEditorDrawerProps {
  open: boolean;
  initialItem: QaItem | null;
  categories: string[];
  onClose: () => void;
  onSaved: (item: QaItem, isNew: boolean) => void;
}

export function QaEditorDrawer({
  open,
  initialItem,
  categories,
  onClose,
  onSaved,
}: QaEditorDrawerProps) {
  const [question, setQuestion] = useState("");
  const [category, setCategory] = useState("环境与启动");
  const [answer, setAnswer] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    if (initialItem) {
      setQuestion(initialItem.question);
      setCategory(initialItem.category || categories[0] || "其他");
      setAnswer(initialItem.answer);
    } else {
      setQuestion("");
      setCategory(categories[0] || "环境与启动");
      setAnswer("");
    }
    setError(null);
  }, [open, initialItem, categories]);

  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented) {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, onClose]);

  const categoryOptions = useMemo(
    () =>
      (categories.length ? categories : ["环境与启动", "实验与运行", "指标与结论", "故障排查", "其他"]).map(
        (c) => ({ value: c, label: c })
      ),
    [categories]
  );

  if (!open) return null;

  async function handleSubmit() {
    if (!question.trim()) {
      setError("问题不能为空");
      return;
    }
    if (!answer.trim()) {
      setError("解决方法不能为空");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const payload = {
        question: question.trim(),
        category,
        answer: answer.trim(),
      };
      if (initialItem) {
        const res = await apiPut<{ item: QaItem }>(
          `/api/v1/qa/${encodeURIComponent(initialItem.id)}`,
          payload
        );
        onSaved(res.item, false);
      } else {
        const res = await apiPost<{ item: QaItem }>("/api/v1/qa", payload);
        onSaved(res.item, true);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/40 backdrop-blur-[1px]"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-lg bg-[var(--surface-card)] h-full border-l border-[var(--border-color)] flex flex-col shadow-2xl">
        <div className="h-14 px-5 border-b border-[var(--border-color)] flex items-center justify-between">
          <h2 className="text-base font-semibold">
            {initialItem ? "编辑 QA 记录" : "新增 QA 记录"}
          </h2>
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={onClose}
            title="关闭"
            aria-label="关闭抽屉"
          >
            <X className="w-4 h-4" />
          </Button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          <div>
            <label className="block text-xs font-medium text-[var(--text-muted)] mb-1.5">
              问题
            </label>
            <input
              type="text"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="例如：为什么 S3 在主表中显示为 N/A？"
              className="w-full h-9 px-3 rounded-lg border border-[var(--border-color)] bg-[var(--surface-bg)] text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)]/70 focus:outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/30"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-[var(--text-muted)] mb-1.5">
              分类
            </label>
            <Select
              value={category}
              onChange={setCategory}
              options={categoryOptions}
              size="md"
              ariaLabel="选择 QA 分类"
            />
          </div>

          <div>
            <div className="flex items-center justify-between mb-1.5">
              <label className="text-xs font-medium text-[var(--text-muted)]">
                解决方法
              </label>
              <span className="text-[11px] text-[var(--text-muted)]">
                支持段落、列表、行内 <code className="inline-code">code</code> 与{" "}
                <code className="inline-code">```代码块```</code>
              </span>
            </div>
            <textarea
              rows={10}
              value={answer}
              onChange={(e) => setAnswer(e.target.value)}
              placeholder={"填写排查步骤或解决命令，例如：\n\n1. 检查 `.env` 中密钥配置\n2. 执行体检命令：\n\n```bash\n.venv/bin/rb doctor --json\n```"}
              className="w-full px-3 py-2.5 rounded-lg border border-[var(--border-color)] bg-[var(--surface-bg)] text-sm text-[var(--text-primary)] leading-relaxed placeholder:text-[var(--text-muted)]/70 focus:outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/30 font-sans resize-y"
            />
          </div>

          {error && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-700 dark:text-rose-300">
              {error}
            </div>
          )}
        </div>

        <div className="p-4 border-t border-[var(--border-color)] flex justify-end gap-2">
          <Button variant="secondary" size="md" onClick={onClose}>
            取消
          </Button>
          <Button variant="primary" size="md" disabled={saving} onClick={handleSubmit}>
            {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
            {initialItem ? "保存修改" : "保存 QA"}
          </Button>
        </div>
      </div>
    </div>
  );
}
