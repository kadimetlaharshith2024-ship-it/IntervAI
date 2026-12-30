import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import {
  Sparkles,
  FileText,
  BrainCircuit,
  Award,
  History,
  ShieldCheck,
  ArrowRight,
  PlusCircle,
  ExternalLink,
  Play,
  RotateCw,
  Clock,
  CheckCircle2,
  Flame,
  Lock,
  X
} from 'lucide-react';
import { listResumes } from '../api/resumes';
import { listUserSessions } from '../api/interview';
import { getRewardsCatalog, redeemReward } from '../api/learning';
import { Button, Badge, Card, CardHeader, CardTitle, CardContent, Skeleton, SkeletonCard } from '../components/ui';

function resolveBackendOrigin() {
  const apiUrl = import.meta.env.VITE_API_URL || 'http://localhost:8000/api/v1';
  return apiUrl.replace(/\/api\/v1\/?$/, '');
}

function buildMediaUrl(relativePath) {
  if (!relativePath) return null;
  if (relativePath.startsWith('http://') || relativePath.startsWith('https://')) {
    return relativePath;
  }
  return `${resolveBackendOrigin()}${relativePath}`;
}

export default function Dashboard() {
  const { user } = useAuth();
  const navigate = useNavigate();

  const [resumes, setResumes] = useState([]);
  const [sessions, setSessions] = useState([]);
  const [rewardsData, setRewardsData] = useState(null);
  const [selectedBadge, setSelectedBadge] = useState(null);
  const [redeemingCode, setRedeemingCode] = useState(null);
  const [badgeFeedback, setBadgeFeedback] = useState(null);
  const [loading, setLoading] = useState(true);

  const fetchData = async () => {
    setLoading(true);
    try {
      const [resumesRes, sessionsRes, rewardsRes] = await Promise.allSettled([
        listResumes(),
        listUserSessions(),
        getRewardsCatalog(),
      ]);

      if (resumesRes.status === 'fulfilled' && Array.isArray(resumesRes.value)) {
        setResumes(resumesRes.value);
      }
      if (sessionsRes.status === 'fulfilled' && Array.isArray(sessionsRes.value)) {
        setSessions(sessionsRes.value);
      }
      if (rewardsRes.status === 'fulfilled' && rewardsRes.value) {
        setRewardsData(rewardsRes.value);
      }
    } catch {
      // Graceful fallback to empty state
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchData();
  }, []);

  const badgeRewards = (rewardsData?.rewards || []).filter((item) => item.type === 'badge');
  const streakPoints = Number(rewardsData?.streak_summary?.streak_points || 0);
  const currentStreak = Number(rewardsData?.streak_summary?.current_streak || 0);

  const handleRedeemBadge = async (badge) => {
    if (!badge || badge.redeemed || redeemingCode) return;
    setRedeemingCode(badge.code);
    setBadgeFeedback(null);
    try {
      const res = await redeemReward(badge.code);
      setBadgeFeedback({ type: 'success', message: res.notice });
      window.dispatchEvent(new CustomEvent('intervai:rewards-updated'));

      const refreshed = await getRewardsCatalog();
      setRewardsData(refreshed);
      const updatedBadge = (refreshed?.rewards || []).find((r) => r.code === badge.code);
      if (updatedBadge) {
        setSelectedBadge(updatedBadge);
      }
    } catch (err) {
      setBadgeFeedback({ type: 'error', message: err.message || 'Unable to claim badge.' });
    } finally {
      setRedeemingCode(null);
    }
  };

  const completedSessions = sessions.filter(
    (s) => (s.status === 'COMPLETED' || s.status === 'ENDED') && s.overall_score !== null
  );
  const activeSession = sessions.find((s) => s.status === 'IN_PROGRESS');

  const averageScore =
    completedSessions.length > 0
      ? Math.round(
          completedSessions.reduce((acc, s) => acc + (s.overall_score || 0), 0) /
            completedSessions.length
        )
      : null;

  const totalQuestionsAnswered = sessions.reduce(
    (acc, s) => acc + (s.completed_questions || 0),
    0
  );

  const getReadinessTier = (avg) => {
    if (avg === null) {
      return { tier: 'Not Assessed Yet', variant: 'neutral' };
    }
    if (avg >= 85) return { tier: 'Strong Mastery (85+)', variant: 'emerald' };
    if (avg >= 70) return { tier: 'Proficient (70+)', variant: 'indigo' };
    if (avg >= 50) return { tier: 'Foundational (50+)', variant: 'amber' };
    return { tier: 'Needs Topic Review', variant: 'rose' };
  };

  const readiness = getReadinessTier(averageScore);

  if (loading) {
    return (
      <div className="space-y-6 animate-fadeIn">
        <div className="py-4 space-y-2">
          <Skeleton className="h-7 w-48" />
          <Skeleton className="h-4 w-96 max-w-full" />
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <SkeletonCard />
          <SkeletonCard />
          <SkeletonCard />
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6 animate-fadeIn">
      {/* =========================================================================
          PAGE HEADER (CLEAN, FOCUSED, LINEAR-INSPIRED)
         ========================================================================= */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-slate-200/80 dark:border-[#1E2433]">
        <div className="space-y-1">
          <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Dashboard
          </h1>
          <p className="text-xs sm:text-sm text-slate-500 dark:text-slate-400">
            Resume-grounded adaptive technical mock interviews.
          </p>
        </div>

        <div className="flex items-center gap-2.5 flex-shrink-0">
          <Button
            variant="secondary"
            size="sm"
            iconLeft={FileText}
            onClick={() => navigate('/resumes')}
          >
            Resumes
          </Button>
          <Button
            variant="primary"
            size="sm"
            iconLeft={BrainCircuit}
            onClick={() => navigate('/interview')}
          >
            Start Interview
          </Button>
        </div>
      </div>

      {/* =========================================================================
          TELEMETRY STATS GRID (CLEAN 3-METRIC SUMMARY)
         ========================================================================= */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        {/* Stat 1: Resumes */}
        <Card className="p-4 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
              Resumes Uploaded
            </span>
            <FileText className="w-4 h-4 text-slate-400 dark:text-slate-500" />
          </div>
          <div className="text-2xl font-bold text-slate-900 dark:text-white">
            {resumes.length}
          </div>
          <p className="text-[11px] text-slate-500 dark:text-slate-400">
            {resumes.length === 1 ? '1 active resume document' : `${resumes.length} active resume documents`}
          </p>
        </Card>

        {/* Stat 2: Interviews */}
        <Card className="p-4 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
              Interviews Completed
            </span>
            <BrainCircuit className="w-4 h-4 text-slate-400 dark:text-slate-500" />
          </div>
          <div className="text-2xl font-bold text-slate-900 dark:text-white">
            {completedSessions.length}
          </div>
          <p className="text-[11px] text-slate-500 dark:text-slate-400">
            {totalQuestionsAnswered} technical answers evaluated
          </p>
        </Card>

        {/* Stat 3: Average Score */}
        <Card className="p-4 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
              Average Performance
            </span>
            <Award className="w-4 h-4 text-slate-400 dark:text-slate-500" />
          </div>
          <div className="flex items-baseline gap-1.5">
            <span className="text-2xl font-bold text-slate-900 dark:text-white">
              {averageScore !== null ? averageScore : '—'}
            </span>
            {averageScore !== null && (
              <span className="text-xs text-slate-500 dark:text-slate-400 font-medium">/ 100</span>
            )}
          </div>
          <p className="text-[11px] text-slate-500 dark:text-slate-400">
            {completedSessions.length > 0 ? 'Across evaluated sessions' : 'Complete an interview to record'}
          </p>
        </Card>
      </div>

      {/* =========================================================================
          MAIN CONTENT COLUMNS
         ========================================================================= */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Left Column (2 Cols): Active Session & Recent Interviews */}
        <div className="lg:col-span-2 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-base sm:text-lg font-bold text-slate-900 dark:text-white flex items-center gap-2">
              <History className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
              <span>Recent Interview Sessions</span>
            </h2>
            <button
              type="button"
              onClick={() => navigate('/history')}
              className="text-xs font-bold text-indigo-600 dark:text-indigo-400 hover:text-indigo-500 flex items-center gap-1 transition-colors cursor-pointer"
            >
              <span>View All History</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>

          {/* Active In-Progress Highlight Banner */}
          {activeSession && (
            <div className="relative overflow-hidden rounded-2xl border border-indigo-200 dark:border-indigo-500/30 bg-indigo-50/70 dark:bg-indigo-500/10 p-5 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 shadow-xs">
              <div className="flex items-center gap-3.5">
                <div className="w-10 h-10 rounded-xl bg-indigo-600 text-white flex items-center justify-center flex-shrink-0 shadow-xs">
                  <Play className="w-4 h-4 fill-current ml-0.5" />
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-bold text-slate-900 dark:text-white">
                      Active Interview Session
                    </span>
                    <Badge variant="indigo" dot size="sm">
                      In Progress
                    </Badge>
                  </div>
                  <p className="text-xs text-indigo-700 dark:text-indigo-300 font-mono mt-0.5">
                    Session {activeSession.id.slice(0, 8)}...
                  </p>
                </div>
              </div>
              <Button
                variant="primary"
                size="sm"
                iconRight={ArrowRight}
                onClick={() => navigate(`/interview/${activeSession.id}`)}
              >
                Resume Interview
              </Button>
            </div>
          )}

          {/* Session Cards or Empty State */}
          {sessions.length === 0 ? (
            <Card className="p-8 text-center space-y-3">
              <div className="w-12 h-12 rounded-2xl bg-indigo-50 dark:bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 flex items-center justify-center mx-auto">
                <BrainCircuit className="w-6 h-6" />
              </div>
              <div className="space-y-1">
                <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                  No interview sessions recorded yet
                </h3>
                <p className="text-xs text-slate-500 dark:text-slate-400 max-w-sm mx-auto leading-relaxed">
                  Select one of your uploaded resumes to begin your first adaptive mock interview session.
                </p>
              </div>
              <div className="pt-2">
                <Button
                  variant="primary"
                  size="sm"
                  iconLeft={Play}
                  onClick={() => navigate('/interview')}
                >
                  Start Practicing
                </Button>
              </div>
            </Card>
          ) : (
            <div className="space-y-3">
              {sessions.slice(0, 4).map((session) => {
                const dateFormatted = session.started_at
                  ? new Date(session.started_at).toLocaleDateString(undefined, {
                      month: 'short',
                      day: 'numeric',
                      hour: '2-digit',
                      minute: '2-digit',
                    })
                  : 'Recent Session';

                const isDone = session.status === 'COMPLETED' || session.status === 'ENDED';

                return (
                  <div
                    key={session.id}
                    onClick={() => navigate(`/interview/${session.id}`)}
                    className="cursor-pointer group rounded-2xl border border-slate-200/80 dark:border-[#202636] bg-white dark:bg-[#11141C] hover:bg-slate-50/80 dark:hover:bg-[#171C26] hover:border-slate-300 dark:hover:border-[#2C3549] p-4.5 shadow-2xs transition-all duration-150 flex items-center justify-between gap-4"
                  >
                    <div className="flex items-center gap-3.5 min-w-0">
                      <div className="w-10 h-10 rounded-xl bg-slate-100 dark:bg-[#181D2A] border border-slate-200 dark:border-[#252C3D] flex items-center justify-center flex-shrink-0 group-hover:bg-indigo-50 dark:group-hover:bg-indigo-500/15 group-hover:border-indigo-200 dark:group-hover:border-indigo-500/30 transition-colors">
                        <BrainCircuit className="w-5 h-5 text-indigo-600 dark:text-indigo-400" />
                      </div>
                      <div className="space-y-1 min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="text-xs sm:text-sm font-bold text-slate-900 dark:text-slate-100 truncate">
                            Mock Interview #{session.id.slice(0, 8)}
                          </span>
                          <Badge variant={isDone ? 'emerald' : 'amber'} size="sm">
                            {session.status}
                          </Badge>
                        </div>
                        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-slate-500 dark:text-slate-400">
                          <span className="flex items-center gap-1">
                            <Clock className="w-3 h-3 text-slate-400" />
                            <span>{dateFormatted}</span>
                          </span>
                          <span>•</span>
                          <span>Difficulty Level {session.current_difficulty || 3}</span>
                          <span>•</span>
                          <span>{session.completed_questions || 0} questions evaluated</span>
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center gap-4 flex-shrink-0">
                      {session.overall_score !== null && session.overall_score !== undefined && (
                        <div className="text-right">
                          <span className="text-base sm:text-lg font-extrabold text-indigo-600 dark:text-indigo-400">
                            {Math.round(session.overall_score)}
                          </span>
                          <span className="text-[10px] text-slate-500 dark:text-slate-400 block -mt-1 font-semibold">
                            / 100
                          </span>
                        </div>
                      )}
                      <span className="text-slate-400 dark:text-slate-500 group-hover:text-indigo-600 dark:group-hover:text-indigo-400 transition-colors">
                        <ArrowRight className="w-4 h-4 group-hover:translate-x-0.5 transition-transform" />
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Right Column (1 Col): Uploaded Resume Documents */}
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-base sm:text-lg font-bold text-slate-900 dark:text-white flex items-center gap-2">
              <FileText className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
              <span>Resume Documents</span>
            </h2>
            <button
              type="button"
              onClick={() => navigate('/resumes')}
              className="text-xs font-bold text-indigo-600 dark:text-indigo-400 hover:text-indigo-500 flex items-center gap-1 transition-colors cursor-pointer"
            >
              <span>Manage</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>

          <Card className="p-5 space-y-4">
            {resumes.length === 0 ? (
              <div className="text-center py-6 space-y-3">
                <div className="w-10 h-10 rounded-xl bg-slate-100 dark:bg-[#181D2A] text-slate-400 dark:text-slate-500 flex items-center justify-center mx-auto">
                  <FileText className="w-5 h-5" />
                </div>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  No resumes uploaded yet
                </p>
                <Button
                  variant="primary"
                  size="sm"
                  iconLeft={PlusCircle}
                  onClick={() => navigate('/resumes')}
                >
                  Upload Resume
                </Button>
              </div>
            ) : (
              <div className="space-y-3">
                {resumes.slice(0, 3).map((resume) => {
                  const detected = resume.detected_sections || {};
                  const detectedCount = Object.values(detected).filter(Boolean).length;

                  return (
                    <div
                      key={resume.id}
                      onClick={() => navigate(`/resumes/${resume.id}`)}
                      className="group cursor-pointer p-3.5 rounded-xl border border-slate-200/80 dark:border-[#202636] bg-slate-50/60 dark:bg-[#141822] hover:bg-slate-100/80 dark:hover:bg-[#1A202E] hover:border-indigo-200 dark:hover:border-indigo-500/30 transition-all flex items-center justify-between gap-3 shadow-2xs"
                    >
                      <div className="min-w-0 space-y-1">
                        <p className="text-xs font-bold text-slate-900 dark:text-slate-100 truncate group-hover:text-indigo-600 dark:group-hover:text-indigo-400 transition-colors">
                          {resume.filename}
                        </p>
                        <div className="flex items-center gap-2 text-[11px] text-slate-500 dark:text-slate-400">
                          <span>{detectedCount}/6 sections parsed</span>
                          <span>•</span>
                          <span className="text-emerald-600 dark:text-emerald-400 font-semibold">
                            Grounded
                          </span>
                        </div>
                      </div>
                      <ExternalLink className="w-3.5 h-3.5 text-slate-400 dark:text-slate-500 group-hover:text-indigo-600 dark:group-hover:text-indigo-400 flex-shrink-0" />
                    </div>
                  );
                })}

                <Button
                  variant="outline"
                  size="sm"
                  iconLeft={PlusCircle}
                  onClick={() => navigate('/resumes')}
                  className="w-full justify-center"
                >
                  Upload Additional Resume
                </Button>
              </div>
            )}
          </Card>
        </div>
      </div>

      {/* =========================================================================
          STREAK BADGES SHOWCASE
         ========================================================================= */}
      {badgeRewards.length > 0 && (
        <section className="space-y-3" data-testid="dashboard-badges-section">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Award className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
              <h2 className="text-base sm:text-lg font-bold text-slate-900 dark:text-white">
                Streak Badges
              </h2>
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-amber-50 dark:bg-amber-500/10 text-amber-700 dark:text-amber-300 border border-amber-200/80 dark:border-amber-500/20">
                <Flame className="w-3 h-3" />
                {currentStreak}d • {streakPoints.toLocaleString()} SP
              </span>
            </div>

            <button
              type="button"
              onClick={() => navigate('/rewards')}
              className="text-xs font-bold text-indigo-600 dark:text-indigo-400 hover:text-indigo-500 flex items-center gap-1 transition-colors cursor-pointer self-start sm:self-auto"
            >
              <span>Manage Rewards</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>

          <Card className="p-4 sm:p-5">
            <p className="text-xs text-slate-500 dark:text-slate-400 mb-4">
              Click any locked badge to preview its unlocked design. Redeem a badge to display it beside your name in the top-left corner.
            </p>

            <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3">
              {badgeRewards.map((badge) => {
                const imgUrl = buildMediaUrl(
                  badge.redeemed
                    ? badge.badge_image_url || badge.badge_locked_image_url
                    : badge.badge_locked_image_url || badge.badge_image_url
                );
                const isAffordable = !badge.redeemed && streakPoints >= badge.cost_sp;

                return (
                  <button
                    key={badge.code}
                    type="button"
                    onClick={() => {
                      setBadgeFeedback(null);
                      setSelectedBadge(badge);
                    }}
                    data-testid={`dashboard-badge-${badge.code}`}
                    className={`group relative rounded-xl p-3 border text-center transition-all duration-150 cursor-pointer flex flex-col items-center gap-2 ${
                      badge.redeemed
                        ? 'bg-emerald-50/70 dark:bg-emerald-500/10 border-emerald-200 dark:border-emerald-500/30 hover:border-emerald-400'
                        : isAffordable
                        ? 'bg-indigo-50/60 dark:bg-indigo-500/10 border-indigo-200 dark:border-indigo-500/30 hover:border-indigo-400'
                        : 'bg-slate-50/70 dark:bg-[#141822] border-slate-200/80 dark:border-[#202636] hover:border-slate-300 dark:hover:border-[#323B52]'
                    }`}
                  >
                    <div className="w-16 h-16 flex items-center justify-center">
                      {imgUrl ? (
                        <img
                          src={imgUrl}
                          alt={badge.name}
                          className="w-full h-full object-contain group-hover:scale-105 transition-transform duration-150"
                        />
                      ) : (
                        <Award className="w-10 h-10 text-slate-400" />
                      )}
                    </div>

                    <div className="space-y-0.5 w-full">
                      <p className="text-[11px] font-bold text-slate-900 dark:text-slate-100 leading-tight truncate">
                        {badge.name}
                      </p>
                      {badge.redeemed ? (
                        <span className="inline-flex items-center gap-0.5 text-[10px] font-semibold text-emerald-600 dark:text-emerald-400">
                          <CheckCircle2 className="w-3 h-3" />
                          Claimed
                        </span>
                      ) : (
                        <p className="text-[10px] font-semibold text-slate-500 dark:text-slate-400">
                          {badge.cost_sp.toLocaleString()} SP
                        </p>
                      )}
                    </div>
                  </button>
                );
              })}
            </div>
          </Card>
        </section>
      )}

      {/* Badge Preview Modal (reveals unlocked badge when clicking locked/unlocked tile) */}
      {selectedBadge && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/70 backdrop-blur-sm"
          onClick={() => setSelectedBadge(null)}
          role="dialog"
          aria-modal="true"
          aria-label={selectedBadge.name}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            data-testid="dashboard-badge-modal"
            className="w-full max-w-sm rounded-2xl bg-white dark:bg-[#11141C] border border-slate-200 dark:border-[#252C3D] shadow-2xl p-6 space-y-4"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="text-[10px] font-bold uppercase tracking-wider text-indigo-600 dark:text-indigo-400">
                  {selectedBadge.redeemed ? 'Unlocked Badge' : 'Badge Preview'}
                </p>
                <h3 className="text-lg font-bold text-slate-900 dark:text-white leading-tight mt-0.5">
                  {selectedBadge.name}
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setSelectedBadge(null)}
                aria-label="Close badge preview"
                className="w-8 h-8 rounded-lg bg-slate-100 dark:bg-[#1A202E] hover:bg-slate-200 dark:hover:bg-[#232B3D] text-slate-500 dark:text-slate-300 flex items-center justify-center cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="py-5 rounded-xl bg-slate-50 dark:bg-[#0D1017] border border-slate-200/80 dark:border-[#1E2433] flex flex-col items-center justify-center gap-2">
              {selectedBadge.badge_image_url ? (
                <img
                  src={buildMediaUrl(selectedBadge.badge_image_url)}
                  alt={`${selectedBadge.name} unlocked`}
                  data-testid="dashboard-badge-unlocked-image"
                  className="w-36 h-36 object-contain"
                />
              ) : (
                <Award className="w-16 h-16 text-indigo-500" />
              )}
              <p className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
                Maintain ~{selectedBadge.min_days_hint} days of practice
              </p>
            </div>

            <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
              {selectedBadge.description}
            </p>

            {badgeFeedback && (
              <div
                className={`rounded-xl px-3 py-2 text-xs font-semibold border ${
                  badgeFeedback.type === 'success'
                    ? 'bg-emerald-50 dark:bg-emerald-500/10 border-emerald-200 dark:border-emerald-500/30 text-emerald-700 dark:text-emerald-300'
                    : 'bg-rose-50 dark:bg-rose-500/10 border-rose-200 dark:border-rose-500/30 text-rose-700 dark:text-rose-300'
                }`}
              >
                {badgeFeedback.message}
              </div>
            )}

            <div className="flex items-center justify-between pt-3 border-t border-slate-200/80 dark:border-[#1E2433]">
              <div>
                <p className="text-[10px] font-semibold text-slate-500 dark:text-slate-400">
                  Required
                </p>
                <p className="text-sm font-bold text-slate-900 dark:text-white">
                  {selectedBadge.cost_sp.toLocaleString()} SP
                </p>
              </div>

              {selectedBadge.redeemed ? (
                <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-50 dark:bg-emerald-500/15 border border-emerald-200 dark:border-emerald-500/30 text-xs font-semibold text-emerald-700 dark:text-emerald-300">
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  Claimed
                </span>
              ) : streakPoints >= selectedBadge.cost_sp ? (
                <Button
                  variant="primary"
                  size="sm"
                  disabled={redeemingCode === selectedBadge.code}
                  onClick={() => handleRedeemBadge(selectedBadge)}
                >
                  {redeemingCode === selectedBadge.code ? 'Claiming...' : 'Claim Badge'}
                </Button>
              ) : (
                <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-100 dark:bg-[#1A202E] border border-slate-200 dark:border-[#252C3D] text-xs font-semibold text-slate-600 dark:text-slate-300">
                  <Lock className="w-3.5 h-3.5" />
                  Need {(selectedBadge.cost_sp - streakPoints).toLocaleString()} more SP
                </span>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
