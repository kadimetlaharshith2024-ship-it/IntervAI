import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Crown, Lock, Sparkles, Star } from 'lucide-react';

const WORLD_WIDTH = 440;
const STEP_Y = 122;
const TOP_PADDING = 130;
const BOTTOM_PADDING = 130;

function computeStarsForScore(score) {
  if (score === null || score === undefined) return 1;
  if (score >= 85) return 3;
  if (score >= 70) return 2;
  return 1;
}

function getBiomeTheme(day) {
  if (day <= 5) {
    return {
      name: 'Strawberry Meadow',
      gradient: 'from-pink-400 via-rose-500 to-rose-600',
      rim: 'border-rose-800',
      glow: 'rgba(244, 63, 94, 0.45)',
    };
  }
  if (day <= 10) {
    return {
      name: 'Blueberry Sky Islands',
      gradient: 'from-sky-400 via-blue-500 to-indigo-600',
      rim: 'border-indigo-900',
      glow: 'rgba(56, 189, 248, 0.45)',
    };
  }
  if (day <= 15) {
    return {
      name: 'Mango Caramel Cliffs',
      gradient: 'from-amber-300 via-orange-400 to-orange-600',
      rim: 'border-orange-900',
      glow: 'rgba(251, 146, 60, 0.45)',
    };
  }
  return {
    name: 'Royal Sugar Summit',
    gradient: 'from-fuchsia-400 via-purple-500 to-violet-700',
    rim: 'border-purple-950',
    glow: 'rgba(192, 132, 252, 0.48)',
  };
}

function ExplorerHeroSprite() {
  return (
    <div
      className="animate-candy-bounce pointer-events-none select-none drop-shadow-[0_6px_8px_rgba(15,23,42,0.35)]"
      aria-label="Your explorer avatar"
    >
      <svg width="48" height="54" viewBox="0 0 48 54" fill="none">
        <ellipse cx="24" cy="50" rx="14" ry="3.5" fill="rgba(15,23,42,0.28)" />
        {/* Cape */}
        <path d="M12 29 C8 39, 10 46, 24 46 C38 46, 40 39, 36 29 Z" fill="#EC4899" stroke="#831843" strokeWidth="2" />
        {/* Body */}
        <circle cx="24" cy="36" r="10" fill="#FDE047" stroke="#92400E" strokeWidth="2" />
        {/* Head */}
        <circle cx="24" cy="20" r="13" fill="#FFF7ED" stroke="#9A3412" strokeWidth="2.2" />
        {/* Candy Helmet / Cap */}
        <path d="M11 18 C11 9, 37 9, 37 18 Z" fill="#38BDF8" stroke="#075985" strokeWidth="2" />
        <circle cx="24" cy="11" r="4" fill="#FACC15" stroke="#854D0E" strokeWidth="1.6" />
        {/* Eyes & Cheerful Smile */}
        <circle cx="19" cy="21.5" r="2.1" fill="#1E293B" />
        <circle cx="29" cy="21.5" r="2.1" fill="#1E293B" />
        <circle cx="18.3" cy="20.7" r="0.7" fill="#FFFFFF" />
        <circle cx="28.3" cy="20.7" r="0.7" fill="#FFFFFF" />
        <circle cx="15.5" cy="24" r="2" fill="#FDA4AF" opacity="0.75" />
        <circle cx="32.5" cy="24" r="2" fill="#FDA4AF" opacity="0.75" />
        <path d="M20 25.5 Q24 29 28 25.5" stroke="#9A3412" strokeWidth="2" strokeLinecap="round" fill="none" />
      </svg>
    </div>
  );
}

function PeerCartoonSprite({ peer }) {
  return (
    <div
      className="flex flex-col items-center pointer-events-none select-none"
      title={`${peer.label} · Day ${peer.day_node}`}
    >
      {peer.is_milestone_node && (
        <span className="mb-0.5 px-1.5 py-0.5 rounded-full text-[9px] font-black uppercase tracking-wider bg-gradient-to-r from-amber-300 to-yellow-500 text-amber-950 border border-amber-700 shadow-sm flex items-center gap-0.5">
          <Crown className="w-2.5 h-2.5" />
          Milestone
        </span>
      )}
      <div
        className="w-9 h-9 rounded-full border-2 border-white shadow-[0_4px_10px_rgba(15,23,42,0.3)] flex items-center justify-center relative"
        style={{ backgroundColor: peer.color }}
      >
        {/* Cute candy ears */}
        <span
          className="absolute -top-1.5 left-0.5 w-3 h-3 rounded-full border-2 border-white"
          style={{ backgroundColor: peer.color }}
        />
        <span
          className="absolute -top-1.5 right-0.5 w-3 h-3 rounded-full border-2 border-white"
          style={{ backgroundColor: peer.color }}
        />
        <span className="relative z-10 text-[11px] font-black text-white drop-shadow-xs">
          {peer.initials}
        </span>
      </div>
    </div>
  );
}

export default function SagaMap({
  nodes,
  peers = [],
  onSelectNode,
  maxNodes = 20,
}) {
  const scrollContainerRef = useRef(null);
  const currentNodeRef = useRef(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [lockedToast, setLockedToast] = useState(null);
  const [shakingDay, setShakingDay] = useState(null);

  const totalHeight = TOP_PADDING + (maxNodes - 1) * STEP_Y + BOTTOM_PADDING;

  // Build bottom-to-top S-curve node coordinates (Day 1 at bottom -> Day N at top)
  const coords = useMemo(() => {
    return Array.from({ length: maxNodes }, (_, idx) => {
      const day = idx + 1;
      const y = totalHeight - BOTTOM_PADDING - idx * STEP_Y;
      // Alternating smooth sinusoidal curve keeping avatars safely inside portrait viewport
      const phase = (idx * Math.PI) / 2.2;
      const x = Math.round(WORLD_WIDTH / 2 + Math.sin(phase) * 116);
      return { day, x, y };
    });
  }, [maxNodes, totalHeight]);

  // Build continuous S-curved winding SVG path string from Day 1 upward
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

  // Completed-to-current glowing path segment
  const progressPathD = useMemo(() => {
    const activeDay = activeNode?.day || 1;
    const limitIdx = Math.min(coords.length - 1, Math.max(0, activeDay - 1));
    if (limitIdx === 0) return '';
    let d = `M ${coords[0].x} ${coords[0].y}`;
    for (let i = 0; i < limitIdx; i += 1) {
      const curr = coords[i];
      const next = coords[i + 1];
      const midY = (curr.y + next.y) / 2;
      d += ` C ${curr.x} ${midY}, ${next.x} ${midY}, ${next.x} ${next.y}`;
    }
    return d;
  }, [coords, activeNode]);

  // Smoothly focus camera onto the active current node when the world opens
  useEffect(() => {
    const targetEl = currentNodeRef.current;
    if (targetEl && typeof targetEl.scrollIntoView === 'function') {
      const timer = setTimeout(() => {
        targetEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }, 80);
      return () => clearTimeout(timer);
    }
    return undefined;
  }, [activeNode?.day]);

  const handleScroll = (e) => {
    setScrollTop(e.currentTarget.scrollTop);
  };

  const handleNodeClick = (node) => {
    if (node.state === 'LOCKED_ALLOCATED' || node.state === 'LOCKED_UNALLOCATED') {
      setShakingDay(node.day);
      setLockedToast(
        node.state === 'LOCKED_ALLOCATED'
          ? `Day ${node.day} (${node.skillName}) unlocks after you pass Day ${Math.max(1, (activeNode?.day || 1))}!`
          : `Day ${node.day} is locked. Finish another mock interview to allocate new weaknesses!`
      );
      setTimeout(() => setShakingDay(null), 380);
      setTimeout(() => setLockedToast(null), 3200);
      return;
    }
    onSelectNode(node);
  };

  // Group peer avatar pins cleanly per Day node
  const peersByDay = useMemo(() => {
    const map = {};
    for (const p of peers) {
      if (!map[p.day_node]) map[p.day_node] = [];
      map[p.day_node].push(p);
    }
    return map;
  }, [peers]);

  return (
    <div className="relative w-full max-w-[470px] mx-auto">
      {lockedToast && (
        <div
          role="status"
          className="animate-candy-pop absolute top-3 left-4 right-4 z-30 rounded-2xl bg-gradient-to-r from-amber-400 via-amber-300 to-yellow-400 border-2 border-amber-700 px-3.5 py-2 shadow-[0_6px_0_rgba(146,64,14,0.45)] flex items-center gap-2 text-xs font-extrabold text-amber-950"
        >
          <Lock className="w-4 h-4 flex-shrink-0 text-amber-900" />
          <span>{lockedToast}</span>
        </div>
      )}

      {/* Portrait Fantasy Candy World Container */}
      <div
        ref={scrollContainerRef}
        onScroll={handleScroll}
        data-testid="saga-map-viewport"
        className="relative h-[74vh] min-h-[540px] max-h-[820px] w-full overflow-y-auto overflow-x-hidden rounded-[2rem] border-4 border-pink-200/90 dark:border-indigo-400/35 shadow-[0_24px_60px_-15px_rgba(236,72,153,0.45)] bg-gradient-to-b from-[#a78bfa] via-[#fbcfe8] to-[#bbf7d0]"
      >
        <div
          className="relative mx-auto"
          style={{ width: `${WORLD_WIDTH}px`, height: `${totalHeight}px` }}
        >
          {/* Layer 1: Parallax Atmospheric Fantasy Sky, Clouds & Sugar Sparkles */}
          <div
            className="absolute inset-0 pointer-events-none"
            style={{ transform: `translateY(${Math.round(scrollTop * 0.14)}px)` }}
          >
            <svg
              width={WORLD_WIDTH}
              height={totalHeight}
              viewBox={`0 0 ${WORLD_WIDTH} ${totalHeight}`}
              className="opacity-90"
            >
              <defs>
                <linearGradient id="skyWorld" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#8B5CF6" stopOpacity="0.55" />
                  <stop offset="28%" stopColor="#F472B6" stopOpacity="0.45" />
                  <stop offset="62%" stopColor="#FDE68A" stopOpacity="0.42" />
                  <stop offset="100%" stopColor="#6EE7B7" stopOpacity="0.55" />
                </linearGradient>
              </defs>
              <rect width={WORLD_WIDTH} height={totalHeight} fill="url(#skyWorld)" />

              {/* Fluffy pastel candy clouds spaced along vertical world */}
              {[160, 480, 840, 1210, 1580, 1980, 2320].map((cy, idx) => {
                const cx = idx % 2 === 0 ? 78 : 340;
                return (
                  <g key={cy} transform={`translate(${cx}, ${cy})`}>
                    <ellipse cx="0" cy="14" rx="46" ry="14" fill="#FBCFE8" opacity="0.7" />
                    <circle cx="-18" cy="4" r="18" fill="#FFFFFF" opacity="0.92" />
                    <circle cx="4" cy="-4" r="23" fill="#FFFFFF" opacity="0.95" />
                    <circle cx="24" cy="5" r="16" fill="#FFFFFF" opacity="0.9" />
                  </g>
                );
              })}
            </svg>
          </div>

          {/* Layer 2: Parallax Pastel Rolling Hills, Floating Candy Islands & Lollipop Trees */}
          <div
            className="absolute inset-0 pointer-events-none"
            style={{ transform: `translateY(${Math.round(scrollTop * 0.28)}px)` }}
          >
            <svg width={WORLD_WIDTH} height={totalHeight} viewBox={`0 0 ${WORLD_WIDTH} ${totalHeight}`}>
              {/* Floating islands & scenic lollipop candy trees */}
              {coords.map((pt, i) => {
                if (i % 2 !== 0) return null;
                const onLeft = pt.x > WORLD_WIDTH / 2;
                const decoX = onLeft ? 54 : WORLD_WIDTH - 54;
                const decoY = pt.y - 24;
                return (
                  <g key={`island-${pt.day}`} transform={`translate(${decoX}, ${decoY})`}>
                    {/* Floating Pastel Island Mound */}
                    <path
                      d="M -38 14 Q 0 -10 38 14 Q 24 38 0 42 Q -24 38 -38 14 Z"
                      fill={i % 4 === 0 ? '#A7F3D0' : '#FDE68A'}
                      stroke="#FFFFFF"
                      strokeWidth="2.5"
                    />
                    <path
                      d="M -38 14 Q 0 2 38 14 Q 0 24 -38 14 Z"
                      fill={i % 4 === 0 ? '#34D399' : '#FB7185'}
                      opacity="0.85"
                    />
                    {/* Candy Swirl Lollipop Tree */}
                    <rect x="-2.5" y="-22" width="5" height="28" rx="2.5" fill="#F8FAFC" />
                    <circle cx="0" cy="-26" r="14" fill={i % 4 === 0 ? '#EC4899' : '#38BDF8'} stroke="#FFFFFF" strokeWidth="2.5" />
                    <circle cx="-4" cy="-30" r="4.5" fill="#FFFFFF" opacity="0.55" />
                    <path d="M -8 -26 A 8 8 0 0 1 8 -26" stroke="#FDE047" strokeWidth="2.5" fill="none" />
                  </g>
                );
              })}

              {/* Biome Hill Ridges */}
              <path
                d={`M 0 ${totalHeight} Q 120 ${totalHeight - 160} 260 ${totalHeight - 90} T ${WORLD_WIDTH} ${totalHeight - 140} L ${WORLD_WIDTH} ${totalHeight} Z`}
                fill="#34D399"
                opacity="0.45"
              />
              <path
                d={`M 0 220 Q 140 120 260 190 T ${WORLD_WIDTH} 140 L ${WORLD_WIDTH} 0 L 0 0 Z`}
                fill="#C084FC"
                opacity="0.35"
              />
            </svg>
          </div>

          {/* Layer 3: Continuous Winding S-Curved Candy Stone Path */}
          <svg
            width={WORLD_WIDTH}
            height={totalHeight}
            viewBox={`0 0 ${WORLD_WIDTH} ${totalHeight}`}
            className="absolute inset-0 pointer-events-none"
          >
            <defs>
              <linearGradient id="progressTrailGrad" x1="0" y1="1" x2="0" y2="0">
                <stop offset="0%" stopColor="#34D399" />
                <stop offset="50%" stopColor="#FBBF24" />
                <stop offset="100%" stopColor="#EC4899" />
              </linearGradient>
            </defs>

            {/* Outer Caramel Rim Shadow */}
            <path
              d={fullPathD}
              fill="none"
              stroke="rgba(120, 53, 15, 0.35)"
              strokeWidth="58"
              strokeLinecap="round"
              transform="translate(0, 6)"
            />
            {/* Cream Frosted Path Border */}
            <path
              d={fullPathD}
              fill="none"
              stroke="#FFFBEB"
              strokeWidth="54"
              strokeLinecap="round"
            />
            {/* Sugar Wafer Road Fill */}
            <path
              d={fullPathD}
              fill="none"
              stroke="#F9A8D4"
              strokeWidth="40"
              strokeLinecap="round"
            />
            {/* Active Progress Illuminated Ribbon up to Current Node */}
            {progressPathD && (
              <path
                d={progressPathD}
                fill="none"
                stroke="url(#progressTrailGrad)"
                strokeWidth="36"
                strokeLinecap="round"
                opacity="0.88"
              />
            )}
            {/* Stepping Stone Sugar Stitches */}
            <path
              d={fullPathD}
              fill="none"
              stroke="rgba(255,255,255,0.72)"
              strokeWidth="4"
              strokeDasharray="10 14"
              strokeLinecap="round"
            />
          </svg>

          {/* Layer 4: Glossy 3D Dimensional Level Nodes + Avatars */}
          {coords.map((pt, idx) => {
            const node = nodes[idx] || {
              day: pt.day,
              state: 'LOCKED_UNALLOCATED',
              skillName: null,
              task: null,
            };
            const biome = getBiomeTheme(node.day);
            const isCurrent = node.state === 'CURRENT';
            const isCompleted = node.state === 'COMPLETED';
            const isLocked =
              node.state === 'LOCKED_ALLOCATED' || node.state === 'LOCKED_UNALLOCATED';
            const isMilestone = node.day % 5 === 0;
            const stars = isCompleted ? computeStarsForScore(node.task?.last_attempt_score) : 0;
            const nodePeers = peersByDay[node.day] || [];

            return (
              <div
                key={`node-${node.day}`}
                ref={isCurrent ? currentNodeRef : undefined}
                style={{ left: `${pt.x}px`, top: `${pt.y}px` }}
                className="absolute -translate-x-1/2 -translate-y-1/2 z-10 flex flex-col items-center"
              >
                {/* Current User Hero Character + TODAY Ribbon */}
                {isCurrent && (
                  <div className="absolute -top-14 left-1/2 -translate-x-1/2 flex flex-col items-center z-20 pointer-events-none">
                    <ExplorerHeroSprite />
                  </div>
                )}

                {/* Peer Social Avatar Pins on Right/Left of Curve */}
                {nodePeers.length > 0 && (
                  <div
                    className={`absolute top-1/2 -translate-y-1/2 z-20 flex items-center gap-1 ${
                      pt.x > WORLD_WIDTH / 2 ? '-left-16' : '-right-16'
                    }`}
                    data-testid={`peer-pin-day-${node.day}`}
                  >
                    {nodePeers.slice(0, 2).map((peer, pIdx) => (
                      <PeerCartoonSprite key={`${peer.initials}-${pIdx}`} peer={peer} />
                    ))}
                  </div>
                )}

                {/* Expanding Beacon Halo on Current Node */}
                {isCurrent && (
                  <span
                    className="animate-candy-ring absolute w-20 h-20 rounded-full bg-emerald-300/65 pointer-events-none"
                    aria-hidden="true"
                  />
                )}

                {/* Glossy 3D Candy Node Button */}
                <button
                  type="button"
                  onClick={() => handleNodeClick(node)}
                  data-testid={`saga-node-${node.day}`}
                  aria-label={`Day ${node.day}${node.skillName ? ` ${node.skillName}` : ''} (${node.state})`}
                  className={`relative group flex items-center justify-center rounded-full border-4 border-white cursor-pointer select-none transition-transform duration-150 focus:outline-none focus-visible:ring-4 focus-visible:ring-yellow-300 ${
                    shakingDay === node.day ? 'animate-candy-shake' : ''
                  } ${
                    isCurrent
                      ? 'w-[74px] h-[74px] bg-gradient-to-b from-emerald-300 via-emerald-500 to-green-700 border-b-[8px] border-b-green-900 shadow-[0_12px_25px_rgba(16,185,129,0.55)] hover:scale-110 active:translate-y-1 active:scale-95'
                      : isCompleted
                      ? `w-16 h-16 bg-gradient-to-b ${biome.gradient} border-b-[7px] ${biome.rim} shadow-[0_10px_20px_${biome.glow}] hover:scale-110 active:translate-y-1 active:scale-95`
                      : 'w-14 h-14 bg-gradient-to-b from-slate-200 via-slate-300 to-slate-400 border-b-[6px] border-b-slate-600 opacity-90 hover:scale-105 active:scale-95'
                  }`}
                >
                  {/* Specular Candy Gloss Highlight */}
                  <span
                    className="absolute top-1.5 left-1/2 -translate-x-1/2 w-[62%] h-[30%] rounded-full bg-white/55 pointer-events-none"
                    aria-hidden="true"
                  />

                  {/* Milestone Crown Indicator */}
                  {isMilestone && (
                    <span className="absolute -top-2.5 -right-1.5 w-6 h-6 rounded-full bg-gradient-to-b from-yellow-300 to-amber-500 border-2 border-white flex items-center justify-center shadow-md">
                      <Crown className="w-3 h-3 text-amber-950" />
                    </span>
                  )}

                  {isLocked ? (
                    <div className="flex flex-col items-center leading-none">
                      <Lock className="w-4 h-4 text-slate-700 mb-0.5" />
                      <span className="text-[11px] font-black text-slate-700">{node.day}</span>
                    </div>
                  ) : (
                    <span
                      className={`relative z-10 font-black tracking-tight drop-shadow-[0_2px_2px_rgba(0,0,0,0.45)] text-white ${
                        isCurrent ? 'text-2xl' : 'text-xl'
                      }`}
                    >
                      {node.day}
                    </span>
                  )}
                </button>

                {/* Completed 1–3 Gold Stars Beneath Node */}
                {isCompleted && (
                  <div
                    className="mt-1 flex items-center gap-0.5 px-2 py-0.5 rounded-full bg-amber-950/75 border border-amber-300/60 shadow-sm"
                    data-testid={`node-stars-${node.day}`}
                  >
                    {[1, 2, 3].map((s) => (
                      <Star
                        key={s}
                        className={`w-3.5 h-3.5 ${
                          s <= stars
                            ? 'text-yellow-300 fill-yellow-300 drop-shadow-[0_1px_2px_rgba(0,0,0,0.6)]'
                            : 'text-slate-500/70'
                        }`}
                      />
                    ))}
                  </div>
                )}

                {/* Concise Topic Tag */}
                {node.skillName ? (
                  <span
                    className={`mt-1 px-2.5 py-0.5 rounded-full text-[10px] font-extrabold tracking-wide shadow-sm border max-w-[140px] truncate ${
                      isCurrent
                        ? 'bg-emerald-950/90 text-emerald-100 border-emerald-300 flex items-center gap-1'
                        : isCompleted
                        ? 'bg-white/95 text-rose-900 border-rose-200'
                        : 'bg-slate-800/80 text-slate-100 border-slate-400/50'
                    }`}
                  >
                    {isCurrent && <Sparkles className="w-2.5 h-2.5 text-yellow-300 flex-shrink-0" />}
                    {node.skillName}
                  </span>
                ) : (
                  <span className="mt-1 px-2 py-0.5 rounded-full text-[9px] font-bold bg-slate-900/45 text-white/90 border border-white/25">
                    Interview Unlock
                  </span>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
