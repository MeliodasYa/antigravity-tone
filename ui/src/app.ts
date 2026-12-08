import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from '@modelcontextprotocol/ext-apps';

interface LevelDef {
  name: string;
  text: string;
}

interface ToneSet {
  id: string;
  name: string;
  bounds: number[];
  levels: LevelDef[];
  isCustom?: boolean;
}

interface SlotItem {
  setId: string;
  tone: number;
}

interface TargetConversation {
  id: string;
  title: string;
  override: boolean;
  setId: string;
  tone: number;
  addedAt: number;
  effectiveSetId: string;
  effectiveSetName: string;
  effectiveTone: number;
  effectiveLevelName: string;
  isCurrent: boolean;
}

interface RecentConversation {
  id: string;
  title: string;
  updatedAt: number;
  isTarget: boolean;
  isCurrent: boolean;
}

interface LastApplied {
  enabled: boolean;
  conversationId: string;
  conversationTitle?: string;
  scope?: string;
  setId: string;
  setName: string;
  tone: number | null;
  levelName: string;
  chars: number;
  mode: string;
  at: number;
  preview: string;
}

interface ToneSnapshot {
  enabled: boolean;
  scope: 'all' | 'selected';
  pendingNextNew: boolean;
  currentConversationId: string;
  currentConversationTitle: string;
  targetConversations: TargetConversation[];
  targetCount: number;
  recentConversations: RecentConversation[];
  setId: string;
  setName: string;
  tone: number;
  levelIndex: number;
  levelName: string;
  levelText: string;
  slots: (SlotItem | null)[];
  sets: ToneSet[];
  lastApplied: LastApplied;
  updatedAt: number;
  notice?: string;
}

const app = new App({ name: '语气旋钮', version: '1.1.0' }, {});

let snap: ToneSnapshot | null = null;
let draftTone: number | null = null;
let editorOpen = false;
let toastMsg = '';
let toastTimer: number | null = null;
let busy = false;

const SVG_SLIDERS = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="7" x2="20" y2="7"/><circle cx="14" cy="7" r="2.5" fill="currentColor" stroke="none"/><line x1="4" y1="17" x2="20" y2="17"/><circle cx="9" cy="17" r="2.5" fill="currentColor" stroke="none"/></svg>`;
const SVG_CLOSE = `<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><line x1="6" y1="6" x2="18" y2="18"/><line x1="18" y1="6" x2="6" y2="18"/></svg>`;
const SVG_EDIT = `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>`;
const SVG_IMPORT = `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>`;
const SVG_PLUS = `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>`;
const SVG_REFRESH = `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16"/><path d="M16 16h5v5"/></svg>`;

function esc(str: string): string {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function showToast(msg: string): void {
  toastMsg = msg;
  render();
  if (toastTimer !== null) window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    toastMsg = '';
    render();
  }, 2200);
}

function getActiveSet(s: ToneSnapshot): ToneSet {
  return s.sets.find((x) => x.id === s.setId) || s.sets[0];
}

function levelIndexOf(tone: number, bounds: number[]): number {
  for (let i = 0; i < bounds.length; i++) {
    if (tone <= bounds[i]) return i;
  }
  return Math.max(0, bounds.length - 1);
}

function shortSetTag(setId: string): string {
  if (setId === 'duandaoqian') return '端→欠';
  if (setId === 'yingdaoruan') return '硬→软';
  return '默';
}

function formatTimeAgo(ms: number): string {
  if (!ms) return '';
  const diff = Math.max(0, Math.floor((Date.now() - ms) / 1000));
  if (diff < 60) return `${diff} 秒前`;
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
  return `${Math.floor(diff / 3600)} 小时前`;
}

async function callServer(name: string, args: Record<string, unknown> = {}): Promise<void> {
  if (busy) return;
  busy = true;
  try {
    const res = await app.callServerTool({ name, arguments: args });
    if (res && res.structuredContent) {
      snap = res.structuredContent as unknown as ToneSnapshot;
      draftTone = null;
      if (snap.notice) showToast(snap.notice);
    }
  } catch (err) {
    showToast(`操作失败：${err instanceof Error ? err.message : String(err)}`);
  } finally {
    busy = false;
    render();
  }
}

function renderScopeSection(s: ToneSnapshot): string {
  const isSelected = s.scope === 'selected';
  const targets = s.targetConversations || [];
  const overrideCount = targets.filter((t) => t.override).length;
  const currentInTargets = Boolean(
    s.currentConversationId && targets.some((t) => t.id === s.currentConversationId)
  );

  let badgeClass = '';
  let badgeLabel = '总开关已停用';
  if (s.enabled) {
    if (!isSelected) {
      badgeClass = 'on';
      badgeLabel = '全部生效';
    } else if (s.targetCount > 0) {
      badgeClass = 'blue';
      badgeLabel = `仅对 ${s.targetCount} 个生效`;
    } else {
      badgeClass = 'warn';
      badgeLabel = '未指定对话（零注入）';
    }
  }

  let bodyHtml = '';
  if (!isSelected) {
    const savedHint =
      s.targetCount > 0
        ? `（已保存 ${s.targetCount} 个指定对话${overrideCount > 0 ? `，其中 ${overrideCount} 个已锁定专属档位` : ''}）`
        : '';
    bodyHtml = `<div class="scope-hint">当前对所有对话生效；切到「仅指定对话」后可限定生效范围。${savedHint}</div>`;
  } else {
    const curBtn = s.currentConversationId
      ? currentInTargets
        ? `<button class="apple-btn apple-btn-secondary" id="btn-unbind-current" type="button">移出当前对话</button>`
        : `<button class="apple-btn apple-btn-tinted" id="btn-bind-current" type="button">${SVG_PLUS}绑定当前对话</button>`
      : '';

    const pendingBtn = s.pendingNextNew
      ? `<button class="apple-btn apple-btn-warn" id="btn-toggle-pending" type="button">已预约下个新对话（取消）</button>`
      : `<button class="apple-btn apple-btn-secondary" id="btn-toggle-pending" type="button">预约下一新对话</button>`;

    const curLine = s.currentConversationId
      ? `<div class="active-conv-meta">当前活跃：${esc(s.currentConversationTitle || '当前对话')} (<span class="tabular-nums">${esc(s.currentConversationId.slice(0, 8))}</span>)</div>`
      : '';

    const recent = s.recentConversations || [];
    const defaultPick = recent.find((r) => !r.isTarget) || recent[0];
    const recentOptions = recent.length
      ? recent
          .map((r) => {
            const tags: string[] = [];
            if (r.isCurrent) tags.push('当前');
            if (r.isTarget) tags.push('已指定');
            const tagTxt = tags.length ? ` [${tags.join('·')}]` : '';
            const selectedAttr = defaultPick && r.id === defaultPick.id ? 'selected' : '';
            return `<option value="${esc(r.id)}" ${selectedAttr}>${esc(r.title)}${esc(tagTxt)} · ${esc(r.id.slice(0, 8))}</option>`;
          })
          .join('')
      : `<option value="">暂无最近对话</option>`;

    const listItemsHtml = targets.length
      ? `<div class="target-list">${targets
          .map((t) => {
            const modeLine = t.override
              ? `<span class="target-mode is-override">专属档位 · ${esc(t.effectiveSetName)} <span class="tabular-nums">${t.effectiveTone}/10</span> · ${esc(t.effectiveLevelName)}</span>`
              : `<span class="target-mode">跟随旋钮 · ${esc(t.effectiveSetName)} <span class="tabular-nums">${t.effectiveTone}/10</span> · ${esc(t.effectiveLevelName)}</span>`;
            const actionBtns = t.override
              ? `<button class="mini-btn" data-lock-current="${esc(t.id)}" type="button">更新为当前档位</button><button class="mini-btn" data-follow-global="${esc(t.id)}" type="button">改回跟随旋钮</button>`
              : `<button class="mini-btn" data-lock-current="${esc(t.id)}" type="button">锁定当前档位</button>`;
            return `
              <div class="target-item">
                <div class="target-top">
                  <div class="target-title-wrap">
                    <span class="target-title" title="${esc(t.title)}">${esc(t.title)}</span>
                    ${t.isCurrent ? `<span class="mini-pill">当前</span>` : ''}
                    <span class="target-id tabular-nums" title="${esc(t.id)}">${esc(t.id.slice(0, 8))}</span>
                  </div>
                  <button class="icon-close-btn" data-remove-target="${esc(t.id)}" type="button" aria-label="移出 ${esc(t.title)}">${SVG_CLOSE}</button>
                </div>
                <div class="target-sub-row">
                  ${modeLine}
                  <div class="target-actions">${actionBtns}</div>
                </div>
              </div>
            `;
          })
          .join('')}</div>`
      : `<div class="empty-hint">暂未指定对话；可点击「绑定当前对话」、从下拉列表添加，或「预约下一新对话」。</div>`;

    bodyHtml = `
      <div class="scope-body">
        <div class="btn-row">
          ${curBtn}
          ${pendingBtn}
          <button class="apple-btn apple-btn-secondary" id="btn-refresh-convs" type="button">${SVG_REFRESH}刷新</button>
        </div>
        ${curLine}
        <div class="add-conv-row">
          <select class="apple-select" id="sel-recent-conv">${recentOptions}</select>
          <button class="apple-btn apple-btn-primary" id="btn-add-recent" type="button">添加</button>
        </div>
        <div class="add-conv-row">
          <input class="apple-input" id="input-manual-conv" placeholder="或粘贴完整对话 ID..." />
          <button class="apple-btn apple-btn-secondary" id="btn-add-manual" type="button">绑定</button>
        </div>
        <div class="target-block">
          <div class="target-head">
            <span class="target-head-title">已指定对话 (<span class="tabular-nums">${s.targetCount}</span>)</span>
            ${s.targetCount > 0 ? `<button class="link-btn" id="btn-clear-targets" type="button">全部清空</button>` : ''}
          </div>
          ${listItemsHtml}
        </div>
      </div>
    `;
  }

  return `
    <section class="card">
      <div class="section-head">
        <span class="section-title">生效范围</span>
        <span class="status-badge ${badgeClass}">
          <span class="status-dot"></span>
          ${badgeLabel}
        </span>
      </div>
      <div class="segmented segmented-2">
        <button class="seg-btn ${!isSelected ? 'active' : ''}" data-scope="all" type="button">全部对话</button>
        <button class="seg-btn ${isSelected ? 'active' : ''}" data-scope="selected" type="button">仅指定对话</button>
      </div>
      ${bodyHtml}
    </section>
  `;
}

function render(): void {
  const root = document.getElementById('app');
  if (!root) return;

  if (!snap) {
    root.innerHTML = `<div class="shell"><div class="card"><div class="section-title">正在加载语气旋钮…</div></div></div>`;
    return;
  }

  const s = snap;
  const activeSet = getActiveSet(s);
  const shownTone = draftTone !== null ? draftTone : s.tone;
  const shownIdx = levelIndexOf(shownTone, activeSet.bounds);
  const shownLevel = activeSet.levels[shownIdx] || activeSet.levels[0];
  const pct = (shownTone / 10) * 100;

  let brandSub = 'PreInvocation 动态注入 · 当前零注入';
  if (s.enabled) {
    if (s.scope === 'selected') {
      brandSub = `仅指定对话生效 · ${s.targetCount} 个对话${s.pendingNextNew ? ' · 已预约新对话' : ''}`;
    } else {
      brandSub = '对全部对话生效 · 下一轮生效';
    }
  }

  const setButtonsHtml = s.sets
    .map(
      (st) =>
        `<button class="seg-btn ${st.id === s.setId ? 'active' : ''}" data-set="${esc(st.id)}" type="button">${esc(st.name)}</button>`
    )
    .join('');

  const bandsHtml = activeSet.levels
    .map((lv, idx) => {
      const start = idx === 0 ? 0 : activeSet.bounds[idx - 1] + 1;
      const end = activeSet.bounds[idx];
      const mid = Math.round((start + end) / 2);
      return `<button class="band-chip ${idx === shownIdx ? 'active' : ''}" data-band-tone="${mid}" type="button" title="${esc(lv.name)} (${start}–${end})">${esc(lv.name)}</button>`;
    })
    .join('');

  const slotsHtml = s.slots
    .map((sl, idx) => {
      if (!sl) {
        return `<div class="slot-cell"><button class="slot-btn" data-save-slot="${idx}" type="button" title="点击将当前口吻与档位存到收藏位 ${idx + 1}"><span class="slot-num">+</span><span class="slot-tag">存当前</span></button></div>`;
      }
      const matched = sl.setId === s.setId && sl.tone === shownTone;
      return `
        <div class="slot-cell">
          <button class="slot-btn filled ${matched ? 'is-match' : ''}" data-apply-slot="${idx}" type="button" title="点击切换到 ${esc(shortSetTag(sl.setId))} ${sl.tone}/10">
            <span class="slot-num tabular-nums">${sl.tone}</span>
            <span class="slot-tag">${esc(shortSetTag(sl.setId))}</span>
          </button>
          <button class="slot-clear" data-clear-slot="${idx}" type="button" aria-label="清空收藏位 ${idx + 1}">${SVG_CLOSE}</button>
        </div>
      `;
    })
    .join('');

  const la = s.lastApplied;
  let lastHtml = '尚无注入记录（启用后将在下一轮模型调用时生效）';
  if (la && la.at) {
    const convTag = la.conversationTitle || (la.conversationId ? la.conversationId.slice(0, 8) : '');
    const convPrefix = convTag ? `[${esc(convTag)}] ` : '';
    if (la.mode === 'disabled') {
      lastHtml = `${convPrefix}已执行停用归零 · ${formatTimeAgo(la.at)}`;
    } else {
      const modeTag = la.mode === 'keepalive' ? '轻量保鲜' : '完整注入';
      lastHtml = `上次注入 ${convPrefix}：${esc(la.setName)} <span class="tabular-nums">${la.tone}/10</span> · ${esc(la.levelName)}（${modeTag}，<span class="tabular-nums">${la.chars}</span> 字 · ${formatTimeAgo(la.at)}）`;
    }
  }

  let editorHtml = '';
  if (editorOpen) {
    const items = activeSet.levels
      .map((lv, idx) => {
        const start = idx === 0 ? 0 : activeSet.bounds[idx - 1] + 1;
        const end = activeSet.bounds[idx];
        return `
          <div class="editor-item">
            <div class="editor-item-head">
              <input class="apple-input" data-edit-name="${idx}" maxlength="24" value="${esc(lv.name)}" style="max-width: 170px; font-weight: 600;" />
              <span class="editor-range tabular-nums">${start}–${end} 档</span>
            </div>
            <textarea class="apple-textarea" data-edit-text="${idx}" maxlength="600">${esc(lv.text)}</textarea>
          </div>
        `;
      })
      .join('');
    editorHtml = `
      <div class="card">
        <div class="section-head">
          <span class="section-title">编辑「${esc(activeSet.name)}」档位文案${activeSet.isCustom ? '（已自定义）' : ''}</span>
          <div class="btn-row">
            <button class="apple-btn apple-btn-secondary" id="btn-reset-levels" type="button">恢复默认</button>
            <button class="apple-btn apple-btn-primary" id="btn-save-levels" type="button">保存文案</button>
          </div>
        </div>
        <div class="editor-list">${items}</div>
      </div>
    `;
  }

  root.innerHTML = `
    <div class="shell">
      <header class="topbar">
        <div class="brand">
          <span class="brand-icon">${SVG_SLIDERS}</span>
          <div>
            <div class="brand-title">语气旋钮</div>
            <div class="brand-sub">${esc(brandSub)}</div>
          </div>
        </div>
        <label class="switch-wrap">
          <span class="switch-label">${s.enabled ? '已启用' : '已停用'}</span>
          <button class="apple-switch" id="btn-toggle" role="switch" aria-checked="${s.enabled ? 'true' : 'false'}" type="button">
            <span class="apple-switch-knob"></span>
          </button>
        </label>
      </header>

      ${renderScopeSection(s)}

      <section class="card ${s.enabled ? '' : 'is-muted'}">
        <div class="section-head">
          <span class="section-title">口吻套（互斥三选一）</span>
          <span class="status-badge ${s.enabled ? 'on' : ''}">
            <span class="status-dot"></span>
            ${s.enabled ? '将在下一轮生效' : '当前零注入'}
          </span>
        </div>
        <div class="segmented">${setButtonsHtml}</div>
      </section>

      <section class="card ${s.enabled ? '' : 'is-muted'}">
        <div class="tone-hero">
          <div class="tone-level-name">${esc(shownLevel.name)}</div>
          <div class="tone-score tabular-nums">${shownTone}<span>/10</span></div>
        </div>
        <div class="slider-wrap">
          <input
            id="tone-slider"
            class="tone-slider"
            type="range"
            min="0"
            max="10"
            step="1"
            value="${shownTone}"
            style="background: linear-gradient(to right, var(--apple-blue) 0%, var(--apple-blue) ${pct}%, var(--apple-fill-secondary) ${pct}%, var(--apple-fill-secondary) 100%);"
          />
          <div class="ticks-row tabular-nums">
            <span>0 正式</span><span>5</span><span>10 随性</span>
          </div>
        </div>
        <div class="bands-bar">${bandsHtml}</div>
        <div class="tone-preview">${esc(shownLevel.text)}</div>
      </section>

      <section class="card">
        <div class="section-head">
          <span class="section-title">快速收藏位（点空格存当前 · 点数字跳回）</span>
        </div>
        <div class="slots-grid">${slotsHtml}</div>
      </section>

      <section class="card">
        <div class="status-row">
          <div class="last-meta">${lastHtml}</div>
        </div>
        ${la && la.preview ? `<div class="last-preview">${esc(la.preview)}</div>` : ''}
        <div class="btn-row" style="margin-top: 10px;">
          <button class="apple-btn apple-btn-tinted" id="btn-toggle-editor" type="button">${SVG_EDIT}${editorOpen ? '收起文案编辑' : '编辑档位文案'}</button>
          <button class="apple-btn apple-btn-secondary" id="btn-import-dsh" type="button">${SVG_IMPORT}从 DSH 导入</button>
        </div>
      </section>

      ${editorHtml}
    </div>
    ${toastMsg ? `<div class="toast">${esc(toastMsg)}</div>` : ''}
  `;

  bindEvents();
}

function bindEvents(): void {
  document.getElementById('btn-toggle')?.addEventListener('click', () => {
    if (!snap) return;
    void callServer('app_update_state', { enabled: !snap.enabled });
  });

  document.querySelectorAll<HTMLButtonElement>('[data-scope]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const sc = btn.dataset.scope;
      if (sc && snap && sc !== snap.scope) {
        void callServer('app_update_state', { scope: sc });
      }
    });
  });

  document.getElementById('btn-bind-current')?.addEventListener('click', () => {
    if (!snap || !snap.currentConversationId) return;
    void callServer('app_add_target', {
      conversation_id: snap.currentConversationId,
      title: snap.currentConversationTitle || undefined,
    });
  });

  document.getElementById('btn-unbind-current')?.addEventListener('click', () => {
    if (!snap || !snap.currentConversationId) return;
    void callServer('app_remove_target', { conversation_id: snap.currentConversationId });
  });

  document.getElementById('btn-toggle-pending')?.addEventListener('click', () => {
    if (!snap) return;
    void callServer('app_set_pending_next', { enabled: !snap.pendingNextNew });
  });

  document.getElementById('btn-refresh-convs')?.addEventListener('click', () => {
    void callServer('app_refresh_conversations', {});
  });

  document.getElementById('btn-add-recent')?.addEventListener('click', () => {
    const sel = document.getElementById('sel-recent-conv') as HTMLSelectElement | null;
    const cid = sel ? sel.value.trim() : '';
    if (!cid) {
      showToast('请先选择一个对话');
      return;
    }
    const found = snap?.recentConversations?.find((r) => r.id === cid);
    void callServer('app_add_target', {
      conversation_id: cid,
      title: found ? found.title : undefined,
    });
  });

  const manualInput = document.getElementById('input-manual-conv') as HTMLInputElement | null;
  const submitManual = (): void => {
    const cid = manualInput ? manualInput.value.trim() : '';
    if (!cid) {
      showToast('请输入对话 ID');
      return;
    }
    void callServer('app_add_target', { conversation_id: cid });
  };
  document.getElementById('btn-add-manual')?.addEventListener('click', submitManual);
  manualInput?.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      submitManual();
    }
  });

  document.getElementById('btn-clear-targets')?.addEventListener('click', () => {
    void callServer('app_clear_targets', {});
  });

  document.querySelectorAll<HTMLButtonElement>('[data-remove-target]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const cid = btn.dataset.removeTarget;
      if (cid) void callServer('app_remove_target', { conversation_id: cid });
    });
  });

  document.querySelectorAll<HTMLButtonElement>('[data-lock-current]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const cid = btn.dataset.lockCurrent;
      if (cid && snap) {
        void callServer('app_update_target', {
          conversation_id: cid,
          override: true,
          set_id: snap.setId,
          tone: snap.tone,
        });
      }
    });
  });

  document.querySelectorAll<HTMLButtonElement>('[data-follow-global]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const cid = btn.dataset.followGlobal;
      if (cid) {
        void callServer('app_update_target', {
          conversation_id: cid,
          override: false,
        });
      }
    });
  });

  document.querySelectorAll<HTMLButtonElement>('[data-set]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const sid = btn.dataset.set;
      if (sid && snap && sid !== snap.setId) {
        void callServer('app_update_state', { set_id: sid });
      }
    });
  });

  const slider = document.getElementById('tone-slider') as HTMLInputElement | null;
  if (slider) {
    slider.addEventListener('input', () => {
      draftTone = Number(slider.value);
      const val = draftTone;
      const rootEl = document.getElementById('app');
      if (!rootEl || !snap) return;
      const activeSet = getActiveSet(snap);
      const idx = levelIndexOf(val, activeSet.bounds);
      const lv = activeSet.levels[idx] || activeSet.levels[0];
      const nameEl = rootEl.querySelector('.tone-level-name');
      const scoreEl = rootEl.querySelector('.tone-score');
      const prevEl = rootEl.querySelector('.tone-preview');
      if (nameEl) nameEl.textContent = lv.name;
      if (scoreEl) scoreEl.innerHTML = `${val}<span>/10</span>`;
      if (prevEl) prevEl.textContent = lv.text;
      const pct = (val / 10) * 100;
      slider.style.background = `linear-gradient(to right, var(--apple-blue) 0%, var(--apple-blue) ${pct}%, var(--apple-fill-secondary) ${pct}%, var(--apple-fill-secondary) 100%)`;
      rootEl.querySelectorAll<HTMLButtonElement>('.band-chip').forEach((chip, cIdx) => {
        chip.classList.toggle('active', cIdx === idx);
      });
    });

    slider.addEventListener('change', () => {
      const targetTone = Number(slider.value);
      void callServer('app_update_state', { tone: targetTone });
    });
  }

  document.querySelectorAll<HTMLButtonElement>('[data-band-tone]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const t = Number(btn.dataset.bandTone);
      if (Number.isFinite(t)) {
        void callServer('app_update_state', { tone: t });
      }
    });
  });

  document.querySelectorAll<HTMLButtonElement>('[data-save-slot]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const idx = Number(btn.dataset.saveSlot);
      void callServer('app_save_slot', { slot_index: idx });
      showToast(`已保存到收藏位 ${idx + 1}`);
    });
  });

  document.querySelectorAll<HTMLButtonElement>('[data-apply-slot]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const idx = Number(btn.dataset.applySlot);
      void callServer('app_apply_slot', { slot_index: idx });
    });
  });

  document.querySelectorAll<HTMLButtonElement>('[data-clear-slot]').forEach((btn) => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const idx = Number(btn.dataset.clearSlot);
      void callServer('app_clear_slot', { slot_index: idx });
    });
  });

  document.getElementById('btn-toggle-editor')?.addEventListener('click', () => {
    editorOpen = !editorOpen;
    render();
  });

  document.getElementById('btn-save-levels')?.addEventListener('click', () => {
    if (!snap) return;
    const activeSet = getActiveSet(snap);
    const levels = activeSet.levels.map((_, idx) => {
      const nameInput = document.querySelector<HTMLInputElement>(`[data-edit-name="${idx}"]`);
      const textInput = document.querySelector<HTMLTextAreaElement>(`[data-edit-text="${idx}"]`);
      return {
        name: nameInput ? nameInput.value : activeSet.levels[idx].name,
        text: textInput ? textInput.value : activeSet.levels[idx].text,
      };
    });
    void callServer('app_save_levels', { set_id: snap.setId, levels });
    showToast('已保存档位文案');
  });

  document.getElementById('btn-reset-levels')?.addEventListener('click', () => {
    if (!snap) return;
    void callServer('app_reset_levels', { set_id: snap.setId });
    showToast('已恢复默认文案');
  });

  document.getElementById('btn-import-dsh')?.addEventListener('click', () => {
    void callServer('app_import_from_dsh', {});
  });
}

app.ontoolinput = () => {
  render();
};

app.ontoolresult = (result) => {
  if (result && result.structuredContent) {
    snap = result.structuredContent as unknown as ToneSnapshot;
    draftTone = null;
    render();
  }
};

app.onhostcontextchanged = (ctx) => {
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
};

async function init(): Promise<void> {
  render();
  await app.connect();
  const ctx = app.getHostContext();
  if (ctx?.theme) applyDocumentTheme(ctx.theme);
  if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
  if (!snap) {
    await callServer('app_get_state', {});
  }
}

void init();
