import React, { useEffect, useState } from 'react';
import {
  Check,
  Flame,
  HeartCrack,
  Lightbulb,
  Play,
  RotateCcw,
  Send,
  Sparkles,
  Star,
  Target,
  Trophy,
  X,
  Zap,
} from 'lucide-react';
import { submitLearningTask } from '../../api/learning';

const BOOSTERS = [
  {
    id: 'concept',
    label: 'Concept Brief',
    icon: Lightbulb,
    gradient: 'from-amber-300 to-amber-500 border-amber-700',
  },
  {
    id: 'keypoints',
    label: 'Key-Point Radar',
    icon: Target,
    gradient: 'from-sky-300 to-blue-500 border-blue-800',
  },
  {
    id: 'boost',
    label: 'Focus Timer',
    icon: Zap,
    gradient: 'from-fuchsia-300 to-pink-500 border-pink-800',
  },
];

function scoreToStars(score) {
  if (score === null || score === undefined) return 0;
  if (score >= 85) return 3;
  if (score >= 70) return 2;
  if (score >= 55) return 1;
  return 0;
}

export default function ChunkyLevelModal({
  node,
  leaderboard = [],
  onClose,
  onCompleted,
}) {
  const [phase, setPhase] = useState('INTRO'); // INTRO | PLAY | WIN | FAIL
  const [previewMode, setPreviewMode] = useState(null); // null | 'WIN' | 'FAIL'
  const [selectedBoosters, setSelectedBoosters] = useState({ concept: true, keypoints: false, boost: false });
  const [answer, setAnswer] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState(null);
  const [attemptResult, setAttemptResult] = useState(null);

  useEffect(() => {
    setPhase('INTRO');
    setPreviewMode(null);
    setAnswer('');
    setSubmitError(null);
    setAttemptResult(null);
  }, [node?.day, node?.task?.id]);

  if (!node || !node.task) return null;
  const task = node.task;
  const isCompletedTask = task.status === 'COMPLETED';
  const effectivePhase = previewMode || phase;

  const winStars =
    attemptResult?.score !== undefined
      ? scoreToStars(attemptResult.score)
      : isCompletedTask
      ? scoreToStars(task.last_attempt_score)
      : 3;

  const toggleBooster = (id) => {
    setSelectedBoosters((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (submitting || !answer.trim()) return;
    setSubmitting(true);
    setSubmitError(null);
    const idempotencyKey =
      typeof crypto !== 'undefined' && crypto.randomUUID
        ? crypto.randomUUID()
        : `task_${task.id}_${Date.now()}`;
    try {
      const result = await submitLearningTask(task.id, answer, idempotencyKey);
      setAttemptResult(result);
      setPreviewMode(null);
      if (result.passed) {
        setPhase('WIN');
        if (onCompleted) {
          onCompleted(result);
        }
      } else {
        setPhase('FAIL');
      }
    } catch (err) {
      setSubmitError(err.message || 'Unable to verify your answer right now.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/65 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-labelledby="chunky-modal-title"
    >
      <div className="animate-candy-pop relative w-full max-w-[430px] rounded-[2rem] border-4 border-amber-300 bg-gradient-to-b from-[#fffaf5] via-[#fff2f8] to-[#ffe4f2] shadow-[0_24px_60px_rgba(15,23,42,0.6),inset_0_3px_0_#ffffff] text-slate-900 overflow-visible">
        {/* Top Folded Ribbon Header */}
        <div className="relative -mt-6 mx-auto w-[84%] flex items-center justify-center">
          <div className="w-full py-2.5 px-5 rounded-2xl bg-gradient-to-b from-pink-400 via-rose-500 to-rose-700 border-2 border-white border-b-[5px] border-b-rose-900 shadow-lg text-center">
            <h2
              id="chunky-modal-title"
              className="text-lg font-black tracking-wide text-white drop-shadow-[0_2px_2px_rgba(0,0,0,0.4)] uppercase"
            >
              Level {node.day} · {node.skillName}
            </h2>
            <p className="text-[11px] font-bold text-rose-100 truncate">
              {task.title}
            </p>
          </div>
        </div>

        {/* Close Candy Button */}
        <button
          type="button"
          onClick={onClose}
          aria-label="Close modal"
          className="absolute -top-3 -right-3 w-10 h-10 rounded-full bg-gradient-to-b from-rose-400 to-red-600 border-3 border-white border-b-[5px] border-b-red-900 text-white shadow-lg flex items-center justify-center hover:scale-105 active:translate-y-0.5 cursor-pointer"
        >
          <X className="w-5 h-5 stroke-[3]" />
        </button>

        <div className="px-5 pt-4 pb-5 space-y-4">
          {/* PREVIEW STATE TOGGLE (Play / Win / Fail) */}
          <div className="flex items-center justify-between gap-2 bg-rose-100/90 border border-rose-200 rounded-xl px-2.5 py-1.5 text-[11px] font-extrabold text-rose-900">
            <span className="flex items-center gap-1">
              <Sparkles className="w-3.5 h-3.5 text-rose-600" />
              State Preview
            </span>
            <div className="flex items-center gap-1">
              {[
                { key: null, label: 'Live' },
                { key: 'WIN', label: 'Win' },
                { key: 'FAIL', label: 'Fail' },
              ].map((opt) => (
                <button
                  key={String(opt.key)}
                  type="button"
                  onClick={() => setPreviewMode(opt.key)}
                  className={`px-2 py-0.5 rounded-lg cursor-pointer transition-colors ${
                    previewMode === opt.key
                      ? 'bg-rose-600 text-white shadow-xs'
                      : 'bg-white/80 text-rose-800 hover:bg-white'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          {/* ================= WIN STATE ================= */}
          {effectivePhase === 'WIN' && (
            <div className="space-y-4 text-center py-2" data-testid="modal-win-state">
              <div className="flex items-center justify-center gap-2 py-1">
                {[1, 2, 3].map((s) => (
                  <div
                    key={s}
                    style={{ animationDelay: `${(s - 1) * 110}ms` }}
                    className={s <= winStars ? 'animate-star-pop' : 'opacity-35'}
                  >
                    <Star
                      className={`w-12 h-12 ${
                        s <= winStars
                          ? 'text-amber-400 fill-yellow-300 drop-shadow-[0_4px_6px_rgba(217,119,6,0.5)]'
                          : 'text-slate-400'
                      }`}
                    />
                  </div>
                ))}
              </div>
              <div className="rounded-2xl bg-gradient-to-b from-emerald-50 to-green-100 border-2 border-emerald-300 p-3.5 space-y-1.5">
                <p className="text-lg font-black text-emerald-900 flex items-center justify-center gap-1.5">
                  <Trophy className="w-5 h-5 text-amber-500" />
                  Level {node.day} Complete!
                </p>
                <p className="text-xs font-bold text-emerald-800">
                  {attemptResult?.feedback ||
                    'Sweet explanation! You covered the core concepts cleanly.'}
                </p>
                <div className="flex items-center justify-center gap-2 pt-1">
                  <span className="px-2.5 py-1 rounded-full text-xs font-black bg-sky-500 text-white shadow-xs">
                    +{attemptResult?.exp_awarded || 25} EXP
                  </span>
                  <span className="px-2.5 py-1 rounded-full text-xs font-black bg-orange-500 text-white shadow-xs flex items-center gap-1">
                    <Flame className="w-3.5 h-3.5" />
                    Streak {attemptResult?.current_streak || 1}
                  </span>
                </div>
              </div>
              <button
                type="button"
                onClick={onClose}
                className="w-full py-3.5 rounded-2xl bg-gradient-to-b from-emerald-400 via-emerald-500 to-green-600 border-2 border-white border-b-[7px] border-b-green-900 text-base font-black tracking-wide text-white shadow-lg hover:brightness-105 active:translate-y-1 active:scale-[0.99] cursor-pointer"
              >
                NEXT LEVEL
              </button>
            </div>
          )}

          {/* ================= FAIL / RETRY STATE ================= */}
          {effectivePhase === 'FAIL' && (
            <div className="space-y-4 text-center py-2" data-testid="modal-fail-state">
              <div className="mx-auto w-16 h-16 rounded-full bg-gradient-to-b from-rose-200 to-rose-400 border-3 border-white shadow-md flex items-center justify-center">
                <HeartCrack className="w-9 h-9 text-rose-800" />
              </div>
              <div className="rounded-2xl bg-rose-50 border-2 border-rose-300 p-3.5 space-y-2 text-left">
                <p className="text-base font-black text-rose-900 text-center">
                  Out of Moves — Needs Review!
                </p>
                <p className="text-xs font-bold text-rose-800 text-center">
                  {attemptResult?.feedback ||
                    'Cover the target key points in your own words to pass this level.'}
                </p>
                {(attemptResult?.missing_points?.length
                  ? attemptResult.missing_points
                  : task.expected_key_points || []
                ).length > 0 && (
                  <div className="flex flex-wrap gap-1.5 justify-center pt-1">
                    {(attemptResult?.missing_points?.length
                      ? attemptResult.missing_points
                      : task.expected_key_points
                    ).map((kp, i) => (
                      <span
                        key={i}
                        className="px-2 py-0.5 rounded-lg bg-white border border-rose-300 text-[11px] font-bold text-rose-900"
                      >
                        {kp}
                      </span>
                    ))}
                  </div>
                )}
              </div>
              <button
                type="button"
                onClick={() => {
                  setPreviewMode(null);
                  setPhase('PLAY');
                }}
                className="w-full py-3.5 rounded-2xl bg-gradient-to-b from-orange-400 via-rose-500 to-red-600 border-2 border-white border-b-[7px] border-b-red-900 text-base font-black tracking-wide text-white shadow-lg flex items-center justify-center gap-2 hover:brightness-105 active:translate-y-1 cursor-pointer"
              >
                <RotateCcw className="w-5 h-5 stroke-[2.5]" />
                RETRY LEVEL
              </button>
            </div>
          )}

          {/* ================= INTRO BRIEF & BOOSTERS ================= */}
          {effectivePhase === 'INTRO' && (
            <>
              {/* Objectives Icon Cards */}
              <div className="grid grid-cols-3 gap-2">
                <div className="rounded-2xl bg-gradient-to-b from-amber-100 to-amber-200 border-2 border-amber-400 p-2 text-center shadow-xs">
                  <Target className="w-5 h-5 text-amber-700 mx-auto mb-0.5" />
                  <p className="text-[10px] font-extrabold text-amber-900 uppercase">Target</p>
                  <p className="text-xs font-black text-amber-950">Score 55+</p>
                </div>
                <div className="rounded-2xl bg-gradient-to-b from-sky-100 to-sky-200 border-2 border-sky-400 p-2 text-center shadow-xs">
                  <Sparkles className="w-5 h-5 text-sky-700 mx-auto mb-0.5" />
                  <p className="text-[10px] font-extrabold text-sky-900 uppercase">Reward</p>
                  <p className="text-xs font-black text-sky-950">+25 EXP</p>
                </div>
                <div className="rounded-2xl bg-gradient-to-b from-emerald-100 to-emerald-200 border-2 border-emerald-400 p-2 text-center shadow-xs">
                  <Lightbulb className="w-5 h-5 text-emerald-700 mx-auto mb-0.5" />
                  <p className="text-[10px] font-extrabold text-emerald-900 uppercase">Key Ideas</p>
                  <p className="text-xs font-black text-emerald-950">
                    {(task.expected_key_points || []).length || 2} Points
                  </p>
                </div>
              </div>

              {/* 3 Toggleable Circular Booster Slots */}
              <div className="rounded-2xl bg-white/85 border-2 border-pink-200 p-3">
                <p className="text-[10px] font-black uppercase tracking-wider text-pink-800 text-center mb-2">
                  Select Study Boosters
                </p>
                <div className="flex items-center justify-around">
                  {BOOSTERS.map((b) => {
                    const Icon = b.icon;
                    const active = !!selectedBoosters[b.id];
                    return (
                      <button
                        key={b.id}
                        type="button"
                        onClick={() => toggleBooster(b.id)}
                        className="flex flex-col items-center gap-1 cursor-pointer group"
                      >
                        <span
                          className={`relative w-12 h-12 rounded-full bg-gradient-to-b ${b.gradient} border-2 border-white border-b-4 flex items-center justify-center text-white shadow-md transition-transform group-hover:scale-105 active:scale-95`}
                        >
                          <Icon className="w-5 h-5" />
                          {active && (
                            <span className="absolute -bottom-1 -right-1 w-5 h-5 rounded-full bg-emerald-500 border-2 border-white flex items-center justify-center shadow">
                              <Check className="w-3 h-3 text-white stroke-[3]" />
                            </span>
                          )}
                        </span>
                        <span className="text-[10px] font-bold text-slate-700">{b.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Compact 3-Row Friend Mini-Leaderboard */}
              {leaderboard.length > 0 && (
                <div className="rounded-2xl bg-amber-50/90 border-2 border-amber-200 p-2.5 space-y-1.5">
                  <p className="text-[10px] font-black uppercase tracking-wider text-amber-800 px-1">
                    Day {node.day} Peer High Scores
                  </p>
                  {leaderboard.slice(0, 3).map((peer, idx) => (
                    <div
                      key={`${peer.label}-${idx}`}
                      className="flex items-center justify-between px-2.5 py-1 rounded-xl bg-white border border-amber-200/80 text-xs font-bold"
                    >
                      <div className="flex items-center gap-2">
                        <span
                          className="w-6 h-6 rounded-full text-white text-[10px] font-black flex items-center justify-center"
                          style={{ backgroundColor: peer.color }}
                        >
                          {peer.initials}
                        </span>
                        <span className="text-slate-800">{peer.label}</span>
                      </div>
                      <span className="text-amber-700 font-black">{peer.best_score} pts</span>
                    </div>
                  ))}
                </div>
              )}

              {/* Oversized Glossy 3D Green PLAY Button */}
              {isCompletedTask ? (
                <div className="rounded-2xl bg-emerald-50 border-2 border-emerald-300 p-3 text-center space-y-1">
                  <p className="text-xs font-black text-emerald-900">
                    Already Completed · Score {task.last_attempt_score ?? 100}
                  </p>
                  <p className="text-[11px] font-semibold text-emerald-800">
                    {task.prompt_text}
                  </p>
                </div>
              ) : (
                <button
                  type="button"
                  onClick={() => setPhase('PLAY')}
                  className="w-full py-3.5 rounded-2xl bg-gradient-to-b from-emerald-400 via-emerald-500 to-green-600 border-2 border-white border-b-[7px] border-b-green-900 text-lg font-black tracking-wider text-white shadow-[0_10px_24px_rgba(16,185,129,0.45)] flex items-center justify-center gap-2 hover:brightness-105 active:translate-y-1 active:scale-[0.98] cursor-pointer"
                >
                  <Play className="w-5 h-5 fill-white" />
                  PLAY
                </button>
              )}
            </>
          )}

          {/* ================= PLAY WORKSPACE ================= */}
          {effectivePhase === 'PLAY' && (
            <form onSubmit={handleSubmit} className="space-y-3" data-testid="modal-play-form">
              {selectedBoosters.concept && (
                <div className="rounded-2xl bg-amber-50 border-2 border-amber-300 p-3 text-xs font-semibold text-amber-950">
                  <span className="block text-[10px] font-black uppercase text-amber-700 mb-0.5">
                    Concept Refresher
                  </span>
                  {task.concept_brief}
                </div>
              )}

              {selectedBoosters.keypoints && (task.expected_key_points || []).length > 0 && (
                <div className="rounded-2xl bg-sky-50 border-2 border-sky-300 p-2.5">
                  <span className="block text-[10px] font-black uppercase text-sky-700 mb-1">
                    Key-Point Radar
                  </span>
                  <div className="flex flex-wrap gap-1.5">
                    {task.expected_key_points.map((kp, idx) => (
                      <span
                        key={idx}
                        className="px-2 py-0.5 rounded-lg bg-white border border-sky-200 text-[11px] font-bold text-sky-900"
                      >
                        {kp}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <div className="rounded-2xl bg-white border-2 border-pink-300 p-3.5 shadow-xs">
                <span className="block text-[10px] font-black uppercase tracking-wider text-rose-600 mb-1">
                  3–5 Min Challenge ({task.task_family.replaceAll('_', ' ')})
                </span>
                <p className="text-sm font-extrabold text-slate-900 leading-snug">
                  {task.prompt_text}
                </p>
              </div>

              <textarea
                rows={4}
                value={answer}
                onChange={(e) => setAnswer(e.target.value)}
                placeholder="Write a clear 2–3 sentence explanation in your own words..."
                className="w-full rounded-2xl border-2 border-pink-300 bg-white px-3.5 py-2.5 text-sm font-medium text-slate-900 focus:outline-none focus:border-emerald-500"
                required
              />

              {submitError && (
                <p className="text-xs font-bold text-rose-700 bg-rose-100 rounded-xl px-3 py-2">
                  {submitError}
                </p>
              )}

              <button
                type="submit"
                disabled={submitting || !answer.trim()}
                className="w-full py-3.5 rounded-2xl bg-gradient-to-b from-emerald-400 via-emerald-500 to-green-600 border-2 border-white border-b-[7px] border-b-green-900 text-base font-black text-white shadow-lg flex items-center justify-center gap-2 disabled:opacity-55 hover:brightness-105 active:translate-y-1 cursor-pointer"
              >
                <Send className="w-4 h-4" />
                {submitting ? 'Checking Answer...' : 'SUBMIT ANSWER'}
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
