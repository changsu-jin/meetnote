import { App, Modal, Notice, TFile } from "obsidian";

export const MAX_REANALYSIS_SPEAKERS = 20;

export interface SpeakerPreview {
	ok: true;
	segments: Array<{ start: number; end: number; speaker: string }>;
	registered_names: Record<string, string>;
}

interface TranscriptBlock {
	label: string;
	offset: number;
	time: string;
	start: number;
	end: number;
	text: string;
}

const clock = "(\\d+:[0-5]\\d:[0-5]\\d)";
const timedLabel = new RegExp(`^### ${clock}(?: ~ ${clock})?\\r?\\n\\*\\*([^*\\r\\n]+)\\*\\*:([^\\r\\n]*)`, "gm");

function seconds(time: string): number {
	return time.split(":").reduce((total, part) => total * 60 + Number(part), 0);
}

function maskFencedCode(content: string): string {
	let fence = "";
	return content.replace(/[^\r\n]+/g, (line) => {
		const marker = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line);
		if (!fence) {
			if (!marker) return line;
			fence = marker[1];
		} else if (marker && marker[1].startsWith(fence) && !marker[2].trim()) {
			fence = "";
		}
		return " ".repeat(line.length);
	});
}

export function readTranscript(content: string): { blocks: TranscriptBlock[]; wallClock: boolean } {
	const markdown = maskFencedCode(content);
	const meeting = /^## 회의 녹취록[ \t]*\r?$/gm;
	const meetingHeadings = [...markdown.matchAll(meeting)];
	const meetingHeading = meetingHeadings[meetingHeadings.length - 1];
	const start = meetingHeading?.index ?? 0;
	const end = markdown.indexOf("<!-- meetnote-end -->", start);
	const section = markdown.slice(start, end < 0 ? undefined : end);
	const heading = /^## 녹취록[ \t]*\r?\n/m.exec(section);
	if (!heading) return { blocks: [], wallClock: false };
	const bodyStart = heading.index + heading[0].length;
	const tail = section.slice(bodyStart);
	const nextSection = /^(?:#{1,2} |### 연관 회의[ \t]*\r?$)/m.exec(tail);
	const body = tail.slice(0, nextSection?.index);
	const blocks = Array.from(body.matchAll(timedLabel), (match) => {
		const [line, first, last, label, text] = match;
		return {
			label,
			offset: start + bodyStart + match.index + line.indexOf("\n") + 3,
			time: last ? `${first} ~ ${last}` : first,
			start: seconds(first),
			end: seconds(last || first),
			text: text.trim(),
		};
	});
	const wallClock = /^> 녹음: \d{4}-\d{2}-\d{2} /m.test(section.slice(0, bodyStart));
	return { blocks, wallClock };
}

export function suggestSpeaker(block: TranscriptBlock, segments: SpeakerPreview["segments"], wallClock: boolean): string {
	// 수동으로 정한 이름과 시작 시각의 초 단위가 없는 이전 회의록은 직접 확인한다.
	if (wallClock || !/^(?:화자\d+|SPEAKER_\d+|재분석 화자 \d+)$/.test(block.label)) return "";
	const end = block.end + 1;
	const overlaps = segments.filter((segment) => segment.start < end && segment.end > block.start);
	if (overlaps.length === 0 || overlaps.some((segment) => segment.speaker !== overlaps[0].speaker)) return "";
	return overlaps[0].speaker;
}

export function replaceTranscriptLabels(content: string, blocks: TranscriptBlock[], labels: string[]): string {
	for (let index = blocks.length - 1; index >= 0; index--) {
		const { offset, label } = blocks[index];
		const selected = labels[index];
		if (!selected || selected === label) continue;
		content = content.slice(0, offset) + selected + content.slice(offset + label.length);
	}
	return content;
}

function safeRegisteredName(name: string | undefined): string | undefined {
	return name && /^[\p{L}\p{M}\p{N} .·'-]+$/u.test(name) ? name : undefined;
}

export class SpeakerReanalysisModal extends Modal {
	private request?: AbortController;

	constructor(
		app: App,
		private readonly file: TFile,
		private readonly analyze: (count: number, signal: AbortSignal) => Promise<SpeakerPreview>,
	) {
		super(app);
	}

	onOpen(): void {
		this.setTitle("화자 재분석");
		this.contentEl.createEl("p", { text: this.file.basename });
		const form = this.contentEl.createEl("form");
		const label = form.createEl("label", { text: "참석자 수 " });
		const count = label.createEl("input", {
			type: "number",
			attr: { min: "1", max: String(MAX_REANALYSIS_SPEAKERS), step: "1", required: "true" },
		});
		const status = form.createEl("p", { attr: { role: "status" } });
		const preview = form.createDiv({ cls: "meetnote-speaker-preview" });
		const actions = form.createDiv({ cls: "meetnote-confirm-actions" });
		const cancel = actions.createEl("button", { text: "취소", type: "button" });
		const start = actions.createEl("button", { text: "재분석", type: "submit", cls: "mod-cta" });
		cancel.onclick = () => this.close();
		form.onsubmit = (event) => {
			event.preventDefault();
			if (start.disabled || !start.isConnected) return;
			count.disabled = true;
			void this.run(count, status, preview, start, actions);
		};
		count.focus();
	}

	onClose(): void {
		this.request?.abort();
		this.contentEl.empty();
	}

	private async run(
		countInput: HTMLInputElement,
		status: HTMLElement,
		preview: HTMLElement,
		start: HTMLButtonElement,
		actions: HTMLElement,
	): Promise<void> {
		const count = countInput.valueAsNumber;
		this.request = new AbortController();
		const { signal } = this.request;
		start.disabled = true;
		status.setText("저장된 오디오에서 화자를 분석하고 있습니다.");
		try {
			const path = this.file.path;
			const snapshot = await this.app.vault.read(this.file);
			const { blocks, wallClock } = readTranscript(snapshot);
			if (blocks.length === 0) throw new Error("회의록에서 시간과 화자가 표시된 녹취 구간을 찾을 수 없습니다.");
			if (signal.aborted) return;
			const result = await this.analyze(count, signal);
			if (signal.aborted) return;
			const speakers = [...new Set(result.segments.map((segment) => segment.speaker))].sort();
			const names = new Map(speakers.map((speaker, index) => [
				speaker, safeRegisteredName(result.registered_names[speaker]) ?? `재분석 화자 ${index + 1}`,
			]));

			status.setText(`지정한 참석자 ${count}명 · 분석된 화자 ${speakers.length}명. 녹취 구간별 화자 표기를 확인해 주세요.`);
			if (wallClock) {
				preview.createEl("p", { text: "이 회의록은 녹음 시작 시각이 분 단위로 기록되어 있습니다. 구간별 화자를 직접 선택해 주세요." });
			}
			start.remove();
			const apply = actions.createEl("button", { text: "화자 표기 적용", type: "button", cls: "mod-cta" });
			const selections = blocks.map((block) => {
				const row = preview.createDiv({ cls: "meetnote-speaker-preview-row" });
				row.createEl("p", { text: `${block.time} · ${block.label}` });
				if (block.text) row.createEl("p", { text: block.text });
				const select = row.createEl("select", { attr: { "aria-label": `${block.time} 화자 표기` } });
				select.createEl("option", { text: "현재 표기 유지", value: "" });
				for (const [speaker, name] of names) {
					const index = speakers.indexOf(speaker) + 1;
					const caption = safeRegisteredName(result.registered_names[speaker])
						? `화자${index} · ${name} (등록 화자)` : name;
					select.createEl("option", { text: caption, value: speaker });
				}
				select.value = suggestSpeaker(block, result.segments, wallClock);
				return select;
			});
			const chosenLabels = () => selections.map((select) => names.get(select.value) ?? "");
			const updateApply = () => {
				apply.disabled = !chosenLabels().some((label, index) => label && label !== blocks[index].label);
			};
			preview.onchange = updateApply;
			updateApply();
			apply.onclick = async () => {
				apply.disabled = true;
				try {
					const nextContent = replaceTranscriptLabels(snapshot, blocks, chosenLabels());
					await this.app.vault.process(this.file, (current) => {
						if (current !== snapshot || this.file.path !== path) {
							throw new Error("미리보기를 연 뒤 회의록이 바뀌었습니다. 다시 재분석해 주세요.");
						}
						return nextContent;
					});
					this.close();
					new Notice("회의록의 화자 표기를 적용했습니다.");
				} catch (error) {
					status.setText(error instanceof Error ? error.message : "회의록을 저장할 수 없습니다.");
					updateApply();
				}
			};
		} catch (error) {
			if (!signal.aborted) {
				status.setText(error instanceof Error ? error.message : "화자 재분석에 실패했습니다.");
				start.disabled = false;
				countInput.disabled = false;
			}
		}
	}
}
