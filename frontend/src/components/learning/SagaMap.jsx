import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Check, Compass, Crown, Lock, Sparkles, Star, Trophy } from 'lucide-react';

const WORLD_WIDTH = 680;
const STEP_Y = 128;
const TOP_PADDING = 150;
const BOTTOM_PADDING = 135;

export function getBiomeForLevel(level) {
  if (level <= 5) {
    return {
      id: 1,
      title: 'Arrays & Hashing Valley',
      subtitle: 'Zone 1 • Core Foundations',
      badgeClass: 'from-emerald-500/25 to-teal-500/20 border-emerald-400/40 text-emerald-200',
      nodeGrad: 'from-emerald-400 via-emerald-500 to-teal-700',
      nodeBevel: 'border-b-teal-950',
      glowRgba: 'rgba(16, 185, 129, 0.48)',
      nebulaColor: '#10B981',
      accentColor: '#2DD4BF',
    };
  }
  if (level <= 10) {
    return {
      id: 2,
      title: 'Trees & Graph Peaks',
      subtitle: 'Zone 2 • Structural Mastery',
      badgeClass: 'from-violet-500/25 to-indigo-500/20 border-violet-400/40 text-violet-200',
      nodeGrad: 'from-violet-400 via-purple-500 to-indigo-700',
      nodeBevel: 'border-b-indigo-950',
      glowRgba: 'rgba(139, 92, 246, 0.48)',
      nebulaColor: '#8B5CF6',
      accentColor: '#A78BFA',
    };
  }
  return {
    id: 3,
    title: 'System Design Citadel',
    subtitle: 'Zone 3 • Architecture & Scale',
    badgeClass: 'from-amber-500/25 to-yellow-500/20 border-amber-400/40 text-amber-200',
    nodeGrad: 'from-amber-300 via-amber-500 to-orange-700',
    nodeBevel: 'border-b-orange-950',
    glowRgba: 'rgba(245, 158, 11, 0.48)',
    nebulaColor: '#F59E0B',
    accentColor: '#FBBF24',
  };
}

function computeStarsForScore(score) {
  if (score === null || score === undefined) return 3;
  if (score >= 85) return 3;
  if (score >= 70) return 2;
  return 1;
}

export default function SagaMap({
  nodes = [],
  peers = [],
  userInitials = 'HK',
  onSelectNode,
}) {
  const viewportRef = useRef(null);
  const activeNodeRef = useRef(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [lockedNotice, setLockedNotice] = useState(null);
  const [shakingDay, setShakingDay] = useState(null);

  const nodeCount = nodes.length || 15;
  const totalHeight = TOP_PADDING + (nodeCount - 1) * STEP_Y + BOTTOM_PADDING;

  // S-curved winding coordinates bottom (Level 1) -> top (Level 15+)
  const coords = useMemo(() => {
    return Array.from({ length: nodeCount }, (_, idx) => {
      const day = idx + 1;
      const y = totalHeight - BOTTOM_PADDING - idx * STEP_Y;
      const x = Math.round(WORLD_WIDTH / 2 + Math.sin((idx * Math.PI) / 2.25) * 168);
      return { day, x, y };
    });
  }, [nodeCount, totalHeight]);

  const fullPathD = useMemo(() => {
    if (coords.length === 0) return '';
    let d = `M ${coords[0].x} ${coords[0].y}`;
    for (let i = 0; i < coords.length - 1; i += 1) {
      const curr = coords[i];
      const next = coords[i + 1];
      const midY = (curr.y + next.y) / 2;
      d += ` C ${curr.x} ${midY}, ${next.x} ${midY}, ${next.x} ${next.y}`;
    }
    return d;
  }, [coords]);

  const activeNode = useMemo(
    () => nodes.find((n) => n.state === 'CURRENT') || nodes[0],
    [nodes]
  );

  const progressPathD = useMemo(() => {
    const activeDay = activeNode?.day || 1;
    const endIdx = Math.min(coords.length - 1, Math.max(0, activeDay - 1));
    if (endIdx <= 0) return '';
    let d = `M ${coords[0].x} ${coords[0].y}`;
    for (let i = 0; i < endIdx; i += 1) {
      const curr = coords[i];
      const next = coords[i + 1];
      const midY = (curr.y + next.y) / 2;
      d += ` C ${curr.x} ${midY}, ${next.x} ${midY}, ${next.x} ${next.y}`;
    }
    return d;
  }, [coords, activeNode]);

  const scrollToCurrent = (behavior = 'smooth') => {
    const el = activeNodeRef.current;
    if (el && typeof el.scrollIntoView === 'function') {
      el.scrollIntoView({ behavior, block: 'center' });
    }
  };

  useEffect(() => {
    const timer = setTimeout(() => scrollToCurrent('smooth'), 90);
    return () => clearTimeout(timer);
  }, [activeNode?.day]);

  const handleNodeClick = (node) => {
    if (node.state === 'LOCKED_ALLOCATED' || node.state === 'LOCKED_UNALLOCATED') {
      setShakingDay(node.day);
      setLockedNotice(
        node.state === 'LOCKED_ALLOCATED'
          ? `Level ${node.day} (${node.title || node.skillName}) unlocks once you clear Level ${activeNode?.day || 1}!`
          : `Level ${node.day} is locked until another mock interview allocates new weaknesses.`
      );
      setTimeout(() => setShakingDay(null), 380);
      setTimeout(() => setLockedNotice(null), 3200);
      return;
    }
    onSelectNode(node);
  };

  const peersByDay = useMemo(() => {
    const grouped = {};
    for (const peer of peers) {
      const key = peer.day_node;
      if (!grouped[key]) grouped[key] = [];
      grouped[key].push(peer);
    }
    return grouped;
  }, [peers]);

  // Biome zone banner anchor positions (placed just below Levels 1, 6, 11)
  const zoneBanners = useMemo(() => {
    const anchors = [1, 6, 11].filter((d) => d <= nodeCount);
    return anchors.map((day) => {
      const coord = coords[day - 1];
      return {
        day,
        y: coord.y + 62,
        biome: getBiomeForLevel(day),
      };
    });
  }, [coords, nodeCount]);

  return (
    <div className="relative flex-1 w-full h-full overflow-hidden bg-[#0B0F19]">
      {/* Scroll-Triggered Locked Level Toast */}
      {lockedNotice && (
        <div
          role="status"
          className="animate-candy-pop fixed bottom-20 left-1/2 -translate-x-1/2 z-30 max-w-md w-[90%] rounded-2xl bg-slate-900/95 border-2 border-amber-400/70 px-4 py-2.5 shadow-[0_12px_30px_rgba(0,0,0,0.65)] backdrop-blur-md flex items-center gap-2.5 text-xs font-bold text-amber-100"
        >
          <Lock className="w-4 h-4 text-amber-400 flex-shrink-0" />
          <span>{lockedNotice}</span>
        </div>
      )}

      {/* Full-Canvas Scrollable Fantasy Tech World */}
      <div
        ref={viewportRef}
        onScroll={(e) => setScrollTop(e.currentTarget.scrollTop)}
        data-testid="saga-map-viewport"
        className="relative w-full h-[calc(100vh-3.5rem)] overflow-y-auto overflow-x-hidden scroll-smooth"
      >
        {/* Parallax Multi-Layer Ambient World Background (Grid + Nebulae + Floating Geometrics) */}
        <div className="fixed inset-0 pointer-events-none overflow-hidden">
          <div
            className="absolute inset-0 opacity-25"
            style={{
              backgroundImage:
                'linear-gradient(to right, rgba(148,163,184,0.12) 1px, transparent 1px), linear-gradient(to bottom, rgba(148,163,184,0.12) 1px, transparent 1px)',
              backgroundSize: '48px 48px',
              transform: `translateY(${Math.round(-scrollTop * 0.08) % 48}px)`,
            }}
          />
          {/* Deep Atmospheric Nebula Blobs */}
          <div
            className="absolute -top-24 -left-24 w-[420px] h-[420px] rounded-full bg-amber-500/12 blur-[110px]"
            style={{ transform: `translateY(${Math.round(scrollTop * 0.12)}px)` }}
          />
          <div
            className="absolute top-[32%] right-[-8%] w-[460px] h-[460px] rounded-full bg-violet-600/16 blur-[120px]"
            style={{ transform: `translateY(${Math.round(scrollTop * 0.18)}px)` }}
          />
          <div
            className="absolute bottom-[-10%] left-[12%] w-[440px] h-[440px] rounded-full bg-emerald-500/14 blur-[110px]"
            style={{ transform: `translateY(${Math.round(-scrollTop * 0.14)}px)` }}
          />
        </div>

        {/* Centered S-Curve Path Stage Inside Full-Bleed Canvas */}
        <div
          className="relative mx-auto pt-24"
          style={{ width: `${WORLD_WIDTH}px`, maxWidth: '100%', height: `${totalHeight + 96}px` }}
        >
          {/* Floating Geometric Crystal Decor Layer (Parallax) */}
          <div
            className="absolute inset-0 pointer-events-none"
            style={{ transform: `translateY(${Math.round(scrollTop * 0.15)}px)` }}
          >
            {coords.map((pt, idx) => {
              if (idx % 2 === 0) return null;
              const onLeft = pt.x > WORLD_WIDTH / 2;
              const decoX = onLeft ? 64 : WORLD_WIDTH - 64;
              const biome = getBiomeForLevel(pt.day);
              return (
                <div
                  key={`geo-${pt.day}`}
                  style={{ left: `${decoX}px`, top: `${pt.y}px` }}
                  className="animate-candy-float absolute -translate-x-1/2 -translate-y-1/2 opacity-55"
                >
                  <div
                    className="w-10 h-10 rotate-45 rounded-xl border border-white/20 backdrop-blur-xs shadow-lg"
                    style={{
                      background: `radial-gradient(circle at 30% 30%, ${biome.accentColor}44, transparent 70%)`,
                      boxShadow: `0 0 24px ${biome.glowRgba}`,
                    }}
                  />
                </div>
              );
            })}
          </div>

          {/* 3 Biome Zone Transition Banners */}
          {zoneBanners.map(({ day, y, biome }) => (
            <div
              key={`zone-${biome.id}`}
              style={{ top: `${y}px` }}
              className="absolute left-1/2 -translate-x-1/2 z-10 pointer-events-none"
            >
              <div
                className={`px-4 py-1.5 rounded-full bg-gradient-to-r ${biome.badgeClass} border backdrop-blur-md shadow-[0_6px_20px_rgba(0,0,0,0.45)] flex items-center gap-2 whitespace-nowrap`}
              >
                <Sparkles className="w-3.5 h-3.5" />
                <span className="text-[11px] font-black tracking-wide uppercase">
                  {biome.title}
                </span>
                <span className="text-[10px] font-semibold opacity-80 hidden sm:inline">
                  • {biome.subtitle}
                </span>
              </div>
            </div>
          ))}

          {/* Dual-Layer Glowing S-Curved Winding SVG Path */}
          <svg
            width={WORLD_WIDTH}
            height={totalHeight}
            viewBox={`0 0 ${WORLD_WIDTH} ${totalHeight}`}
            className="absolute left-1/2 -translate-x-1/2 top-0 pointer-events-none overflow-visible"
          >
            <defs>
              <linearGradient id="sagaBeamGrad" x1="0" y1="1" x2="0" y2="0">
                <stop offset="0%" stopColor="#10B981" />
                <stop offset="48%" stopColor="#06B6D4" />
                <stop offset="78%" stopColor="#A855F7" />
                <stop offset="100%" stopColor="#F59E0B" />
              </linearGradient>
              <filter id="beamGlow" x="-20%" y="-20%" width="140%" height="140%">
                <feGaussianBlur stdDeviation="5" result="blur" />
                <feMerge>
                  <feMergeNode in="blur" />
                  <feMergeNode in="SourceGraphic" />
                </feMerge>
              </filter>
            </defs>

            {/* Dark Recessed Outer Track */}
            <path
              d={fullPathD}
              fill="none"
              stroke="#050811"
              strokeWidth="26"
              strokeLinecap="round"
            />
            <path
              d={fullPathD}
              fill="none"
              stroke="#1E293B"
              strokeWidth="16"
              strokeLinecap="round"
            />
            {/* Subtle Track Centerline */}
            <path
              d={fullPathD}
              fill="none"
              stroke="rgba(148,163,184,0.22)"
              strokeWidth="2.5"
              strokeDasharray="6 10"
              strokeLinecap="round"
            />
            {/* Bright Illuminated Progress Beam up to Active Node */}
            {progressPathD && (
              <path
                d={progressPathD}
                fill="none"
                stroke="url(#sagaBeamGrad)"
                strokeWidth="10"
                strokeLinecap="round"
                filter="url(#beamGlow)"
              />
            )}
          </svg>

          {/* Interactive 3D Tactile Nodes + Hero & Social Signifiers */}
          {coords.map((pt, idx) => {
            const node = nodes[idx];
            if (!node) return null;
            const biome = getBiomeForLevel(node.day);
            const isCompleted = node.state === 'COMPLETED';
            const isCurrent = node.state === 'CURRENT';
            const isBoss = node.day % 5 === 0;
            const isLocked =
              node.state === 'LOCKED_ALLOCATED' || node.state === 'LOCKED_UNALLOCATED';
            const stars = isCompleted ? computeStarsForScore(node.task?.last_attempt_score) : 0;
            const nodePeers = peersByDay[node.day] || [];

            return (
              <div
                key={`node-${node.day}`}
                ref={isCurrent ? activeNodeRef : undefined}
                style={{ left: `${pt.x}px`, top: `${pt.y}px` }}
                className="absolute -translate-x-1/2 -translate-y-1/2 z-10 flex flex-col items-center"
              >
                {/* Floating "START HERE" Badge Above Current Active Node */}
                {isCurrent && (
                  <div className="mb-1.5 px-2.5 py-0.5 rounded-full bg-gradient-to-r from-cyan-400 to-purple-500 text-slate-950 text-[10px] font-black tracking-wider uppercase shadow-[0_0_20px_rgba(34,211,238,0.6)] border border-white/80 animate-bounce pointer-events-none whitespace-nowrap">
                    START HERE
                  </div>
                )}

                {/* Bouncing User Avatar ("HK") Beside Current Node */}
                {isCurrent && (
                  <div
                    className={`absolute top-1/2 -translate-y-1/2 z-20 flex flex-col items-center pointer-events-none ${
                      pt.x > WORLD_WIDTH / 2 ? '-left-16' : '-right-16'
                    }`}
                    aria-label={`Player ${userInitials}`}
                  >
                    <div className="animate-candy-bounce w-11 h-11 rounded-full bg-gradient-to-b from-cyan-300 via-sky-500 to-indigo-700 border-3 border-white shadow-[0_8px_20px_rgba(56,189,248,0.55)] flex items-center justify-center text-xs font-black text-white">
                      {userInitials}
                    </div>
                  </div>
                )}

                {/* Peer / Friend Avatar Signifiers Along the Path */}
                {nodePeers.length > 0 && (
                  <div
                    className={`absolute top-1/2 -translate-y-1/2 z-20 flex items-center gap-1 ${
                      isCurrent
                        ? pt.x > WORLD_WIDTH / 2
                          ? '-right-14'
                          : '-left-14'
                        : pt.x > WORLD_WIDTH / 2
                        ? '-left-16'
                        : '-right-16'
                    }`}
                    data-testid={`peer-pin-day-${node.day}`}
                  >
                    {nodePeers.slice(0, 2).map((peer, pIdx) => (
                      <div key={`${peer.label}-${pIdx}`} className="relative group cursor-help">
                        <div
                          className="w-9 h-9 rounded-full border-2 border-white shadow-[0_6px_14px_rgba(0,0,0,0.55)] flex items-center justify-center text-[11px] font-black text-white transition-transform group-hover:scale-110"
                          style={{ backgroundColor: peer.color }}
                        >
                          {peer.initials}
                        </div>
                        {/* Hover Tooltip */}
                        <div className="pointer-events-none opacity-0 group-hover:opacity-100 transition-opacity absolute bottom-full mb-1.5 left-1/2 -translate-x-1/2 px-2.5 py-1 rounded-lg bg-slate-950/95 border border-white/15 text-[10px] font-bold text-slate-100 whitespace-nowrap shadow-xl z-30">
                          {peer.tooltip || `${peer.label} • Cleared Level ${peer.day_node}`}
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {/* Pulsing Radar Halo for Current Node */}
                {isCurrent && (
                  <span
                    className="animate-candy-ring absolute w-24 h-24 rounded-full bg-cyan-400/45 pointer-events-none"
                    aria-hidden="true"
                  />
                )}

                {/* Tactile 3D-Beveled Node Button */}
                <button
                  type="button"
                  onClick={() => handleNodeClick(node)}
                  data-testid={`saga-node-${node.day}`}
                  aria-label={`Level ${node.day}${node.skillName ? ` ${node.skillName}` : ''} (${node.state})`}
                  style={
                    isCurrent || isCompleted
                      ? { boxShadow: `0 10px 28px ${isCurrent ? 'rgba(34,211,238,0.45)' : biome.glowRgba}` }
                      : undefined
                  }
                  className={`relative flex items-center justify-center rounded-full border-2 transition-all duration-150 cursor-pointer select-none focus:outline-none focus-visible:ring-4 focus-visible:ring-cyan-400 ${
                    shakingDay === node.day ? 'animate-candy-shake' : ''
                  } ${
                    isCurrent
                      ? 'w-[78px] h-[78px] bg-gradient-to-b from-cyan-400 via-indigo-500 to-purple-700 border-cyan-100 border-b-[7px] border-b-purple-950 hover:-translate-y-0.5 hover:scale-105 active:translate-y-1 active:border-b-[3px]'
                      : isBoss && !isLocked
                      ? 'w-[72px] h-[72px] bg-gradient-to-b from-amber-300 via-amber-500 to-orange-700 border-amber-100 border-b-[7px] border-b-amber-950 hover:-translate-y-0.5 hover:scale-105 active:translate-y-1 active:border-b-[3px]'
                      : isCompleted
                      ? `w-16 h-16 bg-gradient-to-b ${biome.nodeGrad} border-white/80 border-b-[6px] ${biome.nodeBevel} hover:-translate-y-0.5 hover:scale-105 active:translate-y-1 active:border-b-[3px]`
                      : isBoss
                      ? 'w-16 h-16 bg-gradient-to-b from-slate-700 to-slate-800 border-amber-400/50 border-b-[6px] border-b-slate-950 opacity-75 hover:opacity-90 active:translate-y-0.5'
                      : 'w-14 h-14 bg-gradient-to-b from-slate-700 to-slate-800 border-slate-500/40 border-b-[5px] border-b-slate-950 opacity-65 hover:opacity-85 active:translate-y-0.5'
                  }`}
                >
                  {/* Glossy Top Bevel Highlight */}
                  <span
                    className="absolute top-1.5 left-1/2 -translate-x-1/2 w-[58%] h-[28%] rounded-full bg-white/35 pointer-events-none"
                    aria-hidden="true"
                  />

                  {/* Boss Crown Pin */}
                  {isBoss && (
                    <span className="absolute -top-2.5 -right-1 w-6 h-6 rounded-full bg-gradient-to-b from-yellow-300 to-amber-500 border-2 border-slate-950 flex items-center justify-center shadow-md">
                      {isLocked ? (
                        <Crown className="w-3 h-3 text-amber-950" />
                      ) : (
                        <Trophy className="w-3 h-3 text-amber-950" />
                      )}
                    </span>
                  )}

                  {isLocked ? (
                    <div className="flex flex-col items-center leading-none">
                      <Lock className="w-4 h-4 text-slate-300 mb-0.5" />
                      <span className="text-[10px] font-black text-slate-300">{node.day}</span>
                    </div>
                  ) : isCompleted ? (
                    <div className="flex flex-col items-center leading-none">
                      <Check className="w-5 h-5 text-white stroke-[3]" />
                      <span className="text-[10px] font-black text-white/95">{node.day}</span>
                    </div>
                  ) : (
                    <span className="text-2xl font-black text-white drop-shadow-[0_2px_4px_rgba(0,0,0,0.5)]">
                      {node.day}
                    </span>
                  )}
                </button>

                {/* Curved 3-Star Cluster Beneath Completed Nodes */}
                {isCompleted && (
                  <div
                    className="mt-1 flex items-center justify-center gap-0.5 px-2 py-0.5 rounded-full bg-slate-950/85 border border-amber-400/40 shadow"
                    data-testid={`node-stars-${node.day}`}
                  >
                    {[1, 2, 3].map((s) => (
                      <Star
                        key={s}
                        className={`w-3.5 h-3.5 ${
                          s === 2 ? '-translate-y-0.5 scale-110' : ''
                        } ${
                          s <= stars
                            ? 'text-amber-300 fill-amber-400 drop-shadow-[0_0_6px_rgba(251,191,36,0.65)]'
                            : 'text-slate-600'
                        }`}
                      />
                    ))}
                  </div>
                )}

                {/* Concise Topic Label */}
                <span
                  className={`mt-1 px-2.5 py-0.5 rounded-full text-[10px] font-bold tracking-tight border max-w-[165px] truncate backdrop-blur-sm ${
                    isCurrent
                      ? 'bg-cyan-950/90 border-cyan-400/60 text-cyan-100'
                      : isCompleted
                      ? 'bg-slate-900/90 border-emerald-400/40 text-emerald-200'
                      : 'bg-slate-900/75 border-slate-700/80 text-slate-400'
                  }`}
                >
                  {node.title || node.skillName || `Level ${node.day}`}
                </span>
              </div>
            );
          })}
        </div>
      </div>

      {/* Floating Bottom-Right "Jump to Current" Button */}
      <button
        type="button"
        onClick={() => scrollToCurrent('smooth')}
        data-testid="jump-to-current"
        className="fixed bottom-6 right-6 z-30 px-4 py-2.5 rounded-2xl bg-gradient-to-b from-cyan-400 to-indigo-600 border border-cyan-200/70 border-b-[5px] border-b-indigo-950 text-xs font-black text-white shadow-[0_12px_28px_rgba(6,182,212,0.45)] flex items-center gap-2 hover:-translate-y-0.5 active:translate-y-1 active:border-b-[2px] cursor-pointer"
      >
        <Compass className="w-4 h-4" />
        <span>Jump to Current</span>
      </button>
    </div>
  );
}
