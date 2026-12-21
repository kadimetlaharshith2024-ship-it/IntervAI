import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import {
  BrainCircuit,
  FileText,
  Send,
  Loader2,
  AlertCircle,
  CheckCircle2,
  RotateCw,
  LogOut,
  ArrowRight,
  Sliders,
  CornerDownLeft,
  ShieldCheck,
  Code2,
} from 'lucide-react';
import {
  getInterviewState,
  submitAnswer,
  endInterview,
} from '../api/interview';
import InterviewScorecard from '../components/InterviewScorecard';
import { Button, Badge, Card, Modal } from '../components/ui';

const CANONICAL_DIFFICULTIES = {
  1: { name: 'Fundamentals (Understand)', variant: 'emerald' },
  2: { name: 'Application (Apply)', variant: 'sky' },
  3: { name: 'Implementation (Build and Debug)', variant: 'indigo' },
  4: { name: 'Architecture (Design and Evaluate)', variant: 'amber' },
  5: { name: 'Advanced Depth (Analyze and Defend)', variant: 'purple' },
};

const SKILLS_QUESTIONS = 3;
const PROJECTS_QUESTIONS = 3;

function isCanceledError(err) {
  return (
    err?.code === 'ERR_CANCELED' ||
    err?.name === 'CanceledError' ||
    err?.name === 'AbortError'
  );
}

function clearSessionDrafts(sessionId) {
  const prefix = `intervai_draft_${sessionId}_`;
  const keysToRemove = [];
  for (let i = 0; i < sessionStorage.length; i += 1) {
    const key = sessionStorage.key(i);
    if (key && key.startsWith(prefix)) {
      keysToRemove.push(key);
    }
  }
  keysToRemove.forEach((key) => sessionStorage.removeItem(key));
}

function formatQuestionFromServer(q) {
  if (!q) return null;
  return {
    question_id: q.question_id,
    question_text: q.question_text,
    category: q.category || 'Technical',
    difficulty: q.difficulty || 2,
    slot_position: q.slot_position,
    slot_type: q.slot_type || (q.target_project ? 'project' : 'skill'),
    source: q.source || null,
    topic: q.topic || q.target_entity || null,
    target_project: q.target_project || null,
    target_entity: q.target_entity || null,
    project_identifier: q.project_identifier || null,
  };
}

export default function InterviewSession() {
  const { sessionId } = useParams();
  const navigate = useNavigate();

  const [sessionState, setSessionState] = useState(null);
  const [loadingState, setLoadingState] = useState(true);
  const [sessionError, setSessionError] = useState(null);
  const [isNotFound, setIsNotFound] = useState(false);
  const [isCompleted, setIsCompleted] = useState(false);

  const [activeQuestion, setActiveQuestion] = useState(null);
  const [candidateAnswer, setCandidateAnswer] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState(null);

  // After submit succeeds, pause briefly on "Answer recorded" before showing the next slot
  const [recordedStep, setRecordedStep] = useState(null);

  const [showEndModal, setShowEndModal] = useState(false);
  const [isEnding, setIsEnding] = useState(false);

  const submittingRef = useRef(false);
  const answerTextareaRef = useRef(null);

  const getDraftKey = useCallback(
    (qId) => `intervai_draft_${sessionId}_${qId}`,
    [sessionId]
  );

  const applyServerState = useCallback(
    (state) => {
      setSessionState(state);

      if (
        state.status === 'COMPLETED' ||
        state.status === 'ENDED' ||
        state.status === 'EVALUATING' ||
        state.status === 'EVALUATION_FAILED'
      ) {
        setIsCompleted(true);
        setActiveQuestion(null);
        return;
      }

      const nextQ = formatQuestionFromServer(state.current_question);
      setActiveQuestion(nextQ);
      setRecordedStep(null);
      setSubmitError(null);

      if (nextQ) {
        const savedDraft = sessionStorage.getItem(getDraftKey(nextQ.question_id));
        setCandidateAnswer(savedDraft || '');
      } else {
        setCandidateAnswer('');
      }
    },
    [getDraftKey]
  );

  const loadSession = useCallback(
    async (signal) => {
      setLoadingState(true);
      setSessionError(null);
      setIsNotFound(false);

      try {
        const state = await getInterviewState(sessionId, { signal });
        if (signal?.aborted) return;
        applyServerState(state);
      } catch (err) {
        if (isCanceledError(err) || signal?.aborted) return;

        if (err?.status === 404) {
          clearSessionDrafts(sessionId);
          setIsNotFound(true);
          setSessionError('This interview session no longer exists or is unavailable.');
        } else {
          setSessionError(err?.message || 'Failed to connect to active interview session.');
        }
      } finally {
        if (!signal?.aborted) {
          setLoadingState(false);
        }
      }
    },
    [sessionId, applyServerState]
  );

  useEffect(() => {
    if (!sessionId) return undefined;
    const controller = new AbortController();
    loadSession(controller.signal);
    return () => controller.abort();
  }, [sessionId, loadSession]);

  const handleAnswerChange = (e) => {
    const val = e.target.value;
    setCandidateAnswer(val);
    const qId = activeQuestion?.question_id;
    if (!qId) return;

    if (val.trim()) {
      sessionStorage.setItem(getDraftKey(qId), val);
    } else {
      sessionStorage.removeItem(getDraftKey(qId));
    }
  };

  const handleSubmitAnswer = async (e) => {
    if (e) e.preventDefault();
    if (submittingRef.current || isSubmitting || !activeQuestion) return;

    const cleanAnswer = candidateAnswer.trim();
    if (!cleanAnswer) {
      setSubmitError('Please enter your answer before submitting.');
      return;
    }

    submittingRef.current = true;
    setIsSubmitting(true);
    setSubmitError(null);

    const qId = activeQuestion.question_id;

    try {
      const submitResult = await submitAnswer({
        question_id: qId,
        session_id: sessionId,
        candidate_answer: cleanAnswer,
      });

      sessionStorage.removeItem(getDraftKey(qId));

      const updatedState = await getInterviewState(sessionId);
      setSessionState(updatedState);

      const nextQ = formatQuestionFromServer(
        updatedState.current_question || submitResult.next_question
      );

      setRecordedStep({
        slotPosition: activeQuestion.slot_position,
        nextQuestion: nextQ,
        interviewComplete: !nextQ,
      });
      setCandidateAnswer('');
    } catch (err) {
      if (!isCanceledError(err)) {
        setSubmitError(err?.message || 'Unable to save your answer. Please retry.');
      }
    } finally {
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  };

  const handleAdvanceToNextQuestion = () => {
    if (!recordedStep?.nextQuestion) return;
    const nextQ = recordedStep.nextQuestion;
    setActiveQuestion(nextQ);
    setRecordedStep(null);
    setSubmitError(null);
    const savedDraft = sessionStorage.getItem(getDraftKey(nextQ.question_id));
    setCandidateAnswer(savedDraft || '');
    if (answerTextareaRef.current) {
      answerTextareaRef.current.focus();
    }
  };

  const handleKeyDown = (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
      if (!isSubmitting && !recordedStep && candidateAnswer.trim()) {
        handleSubmitAnswer();
      }
    }
  };

  const handleConfirmEnd = async () => {
    if (isEnding) return;
    setIsEnding(true);
    try {
      await endInterview(sessionId, 'USER_COMPLETED');
      clearSessionDrafts(sessionId);
      setShowEndModal(false);
      setIsCompleted(true);
    } catch (err) {
      setSubmitError(`Unable to conclude interview: ${err?.message || 'Unknown error'}`);
      setShowEndModal(false);
    } finally {
      setIsEnding(false);
    }
  };

  if (isCompleted) {
    return (
      <InterviewScorecard
        sessionId={sessionId}
        onRestart={() => navigate('/interview')}
      />
    );
  }

  if (loadingState) {
    return (
      <div className="py-24 text-center space-y-4 max-w-md mx-auto animate-fadeIn">
        <Loader2 className="w-10 h-10 text-indigo-600 dark:text-indigo-400 animate-spin mx-auto" />
        <div className="space-y-1">
          <p className="text-sm font-bold text-slate-900 dark:text-white">
            Loading Interview Session...
          </p>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Fetching your current question and progress.
          </p>
        </div>
      </div>
    );
  }

  if (sessionError) {
    return (
      <Card className="p-8 text-center space-y-4 max-w-md mx-auto my-12 border-rose-200 dark:border-rose-500/30">
        <AlertCircle className="w-8 h-8 text-rose-500 mx-auto" />
        <div>
          <h3 className="text-base font-bold text-slate-900 dark:text-white">
            {isNotFound ? 'Interview Session Not Found' : 'Session Unavailable'}
          </h3>
          <p className="text-xs text-rose-600 dark:text-rose-400 mt-1">{sessionError}</p>
        </div>
        <div className="flex items-center justify-center gap-3 pt-2">
          {isNotFound ? (
            <Button variant="primary" size="sm" onClick={() => navigate('/interview')}>
              Start a new interview
            </Button>
          ) : (
            <>
              <Button variant="outline" size="sm" onClick={() => navigate('/interview')}>
                Back to Practice
              </Button>
              <Button variant="primary" size="sm" iconLeft={RotateCw} onClick={() => loadSession()}>
                Retry
              </Button>
            </>
          )}
        </div>
      </Card>
    );
  }

  const progress = sessionState?.progress || {};
  const totalQuestions = progress.total_questions || 6;
  const answeredCount = progress.answered_questions ?? 0;
  const skillsAnswered = progress.skills_answered ?? 0;
  const projectsAnswered = progress.projects_answered ?? 0;
  const allAnswered = answeredCount >= totalQuestions && !activeQuestion;

  const displayQuestion = recordedStep?.nextQuestion || activeQuestion;
  const currentSlot = recordedStep
    ? recordedStep.slotPosition
    : activeQuestion?.slot_position ?? null;
  const currentSlotType = activeQuestion?.slot_type || 'skill';
  const isProjectQuestion = currentSlotType === 'project';
  const isSkillsPhase = currentSlot ? currentSlot <= SKILLS_QUESTIONS : skillsAnswered < SKILLS_QUESTIONS;

  const currentDifficulty = displayQuestion?.difficulty || sessionState?.current_difficulty || 2;
  const difficultyInfo = CANONICAL_DIFFICULTIES[currentDifficulty] || CANONICAL_DIFFICULTIES[2];

  return (
    <div className="space-y-6 animate-fadeIn max-w-6xl mx-auto pb-16">
      {/* Header Bar */}
      <div className="sticky top-18 z-30 rounded-2xl border border-slate-200/90 dark:border-[#202636] bg-white/95 dark:bg-[#11141C]/95 backdrop-blur-md p-4 sm:p-5 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 shadow-sm transition-colors">
        <div className="flex items-center gap-3.5">
          <div className="w-10 h-10 rounded-xl bg-indigo-50 dark:bg-indigo-500/15 border border-indigo-200/80 dark:border-indigo-500/30 text-indigo-600 dark:text-indigo-400 flex items-center justify-center flex-shrink-0 shadow-xs">
            <BrainCircuit className="w-5 h-5" />
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2 mb-1">
              <span className="text-xs font-extrabold text-slate-900 dark:text-white uppercase tracking-wider">
                {currentSlot
                  ? `Question ${currentSlot} of ${totalQuestions}`
                  : allAnswered
                    ? `All ${totalQuestions} Questions Answered`
                    : 'Interview Session'}
              </span>
              <Badge variant="emerald" size="sm" dot>
                LIVE SESSION
              </Badge>
              <Badge variant={difficultyInfo.variant} size="sm">
                Level {currentDifficulty} • {difficultyInfo.name.split(' ')[0]}
              </Badge>
              <span className="text-[11px] font-semibold px-2.5 py-0.5 rounded-full bg-slate-100 dark:bg-[#181D2A] text-slate-600 dark:text-slate-400 border border-slate-200 dark:border-[#262D3D]">
                {answeredCount} / {totalQuestions} Answered
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-bold text-slate-900 dark:text-white uppercase tracking-wider">
                {isSkillsPhase ? 'Technical Skills — Questions 1–3' : 'Projects — Questions 4–6'}
              </span>
              <Badge variant={isSkillsPhase ? 'indigo' : 'amber'} size="sm">
                {isSkillsPhase
                  ? `${skillsAnswered} / ${SKILLS_QUESTIONS}`
                  : `${projectsAnswered} / ${PROJECTS_QUESTIONS}`}
              </Badge>
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 font-sans">
              Session <span className="font-mono text-slate-700 dark:text-slate-300 font-semibold">{sessionId.slice(0, 8)}...</span> • Answers are scored after you finish
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2.5 self-end sm:self-auto">
          <Button
            variant="danger"
            size="sm"
            iconLeft={LogOut}
            onClick={() => setShowEndModal(true)}
          >
            End Interview
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Left Column: Active Question & Answer Form */}
        <div className="lg:col-span-2 space-y-6">
          {recordedStep && (
            <Card className="p-6 sm:p-7 space-y-5 animate-fadeIn">
              <div className="flex items-start gap-3">
                <CheckCircle2 className="w-6 h-6 text-emerald-600 dark:text-emerald-400 flex-shrink-0 mt-0.5" />
                <div className="space-y-1">
                  <h2 className="text-lg font-bold text-slate-900 dark:text-white">
                    Answer recorded
                  </h2>
                  <p className="text-xs sm:text-sm text-slate-600 dark:text-slate-400">
                    {recordedStep.interviewComplete
                      ? 'You have answered all questions. Finish the interview to score your answers and view your scorecard.'
                      : 'Your response has been saved. All answers will be scored together after you finish the interview.'}
                  </p>
                </div>
              </div>

              <div className="pt-3 border-t border-slate-100 dark:border-[#1E2535] flex justify-end">
                {recordedStep.interviewComplete ? (
                  <Button
                    variant="primary"
                    size="md"
                    iconRight={ShieldCheck}
                    onClick={handleConfirmEnd}
                    isLoading={isEnding}
                    disabled={isEnding}
                  >
                    Finish Interview
                  </Button>
                ) : (
                  <Button
                    variant="primary"
                    size="md"
                    iconRight={ArrowRight}
                    onClick={handleAdvanceToNextQuestion}
                  >
                    Next Question
                  </Button>
                )}
              </div>
            </Card>
          )}

          {!recordedStep && !allAnswered && !activeQuestion && (
            <Card className="p-6 sm:p-7 space-y-4">
              <div className="flex items-start gap-3">
                <AlertCircle className="w-6 h-6 text-amber-600 dark:text-amber-400 flex-shrink-0 mt-0.5" />
                <div className="space-y-1">
                  <h2 className="text-lg font-bold text-slate-900 dark:text-white">
                    No active question available
                  </h2>
                  <p className="text-xs sm:text-sm text-slate-600 dark:text-slate-400">
                    The server did not return a question for this session. You can start a new interview below.
                  </p>
                </div>
              </div>
              <div className="pt-3 border-t border-slate-100 dark:border-[#1E2535] flex justify-end">
                <Button variant="primary" size="md" onClick={() => navigate('/interview')}>
                  Start a new interview
                </Button>
              </div>
            </Card>
          )}

          {!recordedStep && allAnswered && (
            <Card className="p-6 sm:p-7 space-y-5 animate-fadeIn">
              <div className="flex items-start gap-3">
                <CheckCircle2 className="w-6 h-6 text-emerald-600 dark:text-emerald-400 flex-shrink-0 mt-0.5" />
                <div className="space-y-1">
                  <h2 className="text-lg font-bold text-slate-900 dark:text-white">
                    All {totalQuestions} answers recorded
                  </h2>
                  <p className="text-xs sm:text-sm text-slate-600 dark:text-slate-400">
                    Click Finish Interview to score your responses and view your scorecard.
                  </p>
                </div>
              </div>
              <div className="pt-3 border-t border-slate-100 dark:border-[#1E2535] flex justify-end">
                <Button
                  variant="primary"
                  size="md"
                  iconRight={ShieldCheck}
                  onClick={handleConfirmEnd}
                  isLoading={isEnding}
                  disabled={isEnding}
                >
                  Finish Interview
                </Button>
              </div>
            </Card>
          )}

          {!recordedStep && activeQuestion && (
            <>
              <Card className="p-6 sm:p-7 space-y-4">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant={difficultyInfo.variant} size="md">
                    Level {activeQuestion.difficulty}: {difficultyInfo.name}
                  </Badge>

                  {isProjectQuestion ? (
                    <>
                      <Badge variant="emerald" size="md" icon={ShieldCheck}>
                        Resume-Grounded
                      </Badge>
                      {activeQuestion.target_project && (
                        <Badge variant="indigo" size="md">
                          Project: {activeQuestion.project_identifier ? `${activeQuestion.project_identifier} — ` : ''}{activeQuestion.target_project}
                        </Badge>
                      )}
                    </>
                  ) : (
                    activeQuestion.topic && (
                      <Badge variant="neutral" size="md">
                        Topic: {activeQuestion.topic}
                      </Badge>
                    )
                  )}
                </div>

                <div className="pt-1">
                  <h2 className="text-lg sm:text-xl font-bold text-slate-900 dark:text-white leading-relaxed tracking-tight">
                    {activeQuestion.question_text}
                  </h2>
                </div>
              </Card>

              <Card className="p-6 sm:p-7 space-y-4">
                <form onSubmit={handleSubmitAnswer} className="space-y-4">
                  <div className="flex items-center justify-between">
                    <label
                      htmlFor="candidate-answer-textarea"
                      className="text-xs font-bold text-slate-700 dark:text-slate-300 uppercase tracking-wider flex items-center gap-1.5"
                    >
                      <Code2 className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
                      <span>Your Technical Response</span>
                    </label>
                    <span className="text-xs font-mono text-slate-500 dark:text-slate-400">
                      {candidateAnswer.length} / 4000 characters
                    </span>
                  </div>

                  <textarea
                    id="candidate-answer-textarea"
                    ref={answerTextareaRef}
                    value={candidateAnswer}
                    onChange={handleAnswerChange}
                    onKeyDown={handleKeyDown}
                    disabled={isSubmitting}
                    placeholder="Write your technical answer here. Explain your reasoning, trade-offs, edge cases, and design choices..."
                    rows={9}
                    maxLength={4000}
                    className="w-full bg-slate-50/50 dark:bg-[#0B0D13] border border-slate-300 dark:border-[#222838] rounded-xl p-4 text-xs sm:text-sm text-slate-900 dark:text-slate-100 placeholder:text-slate-400 dark:placeholder:text-slate-600 font-mono leading-relaxed resize-y focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 dark:focus:border-indigo-500 disabled:opacity-50 transition-all shadow-inner"
                  />

                  {submitError && (
                    <div className="p-3.5 bg-rose-50 dark:bg-rose-500/10 border border-rose-200 dark:border-rose-500/30 rounded-xl text-xs text-rose-800 dark:text-rose-300 flex items-center gap-2">
                      <AlertCircle className="w-4 h-4 text-rose-600 dark:text-rose-400 flex-shrink-0" />
                      <span>{submitError}</span>
                    </div>
                  )}

                  <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3 pt-2 border-t border-slate-100 dark:border-[#1E2535]">
                    <span className="text-xs text-slate-500 dark:text-slate-400 flex items-center gap-1.5">
                      <CornerDownLeft className="w-3.5 h-3.5 text-slate-400" />
                      <span>
                        Press{' '}
                        <kbd className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-[#1A202D] border border-slate-200 dark:border-[#283244] text-slate-700 dark:text-slate-300 font-mono text-[10px]">
                          Ctrl+Enter
                        </kbd>{' '}
                        to submit
                      </span>
                    </span>

                    <Button
                      type="submit"
                      variant="primary"
                      size="md"
                      isLoading={isSubmitting}
                      disabled={isSubmitting || !candidateAnswer.trim()}
                      iconLeft={Send}
                      className="w-full sm:w-auto"
                    >
                      Submit Answer
                    </Button>
                  </div>
                </form>
              </Card>
            </>
          )}
        </div>

        {/* Right Column: Session Status & Structure */}
        <div className="space-y-6">
          <Card className="p-5 space-y-4">
            <h3 className="text-xs font-bold text-slate-900 dark:text-white uppercase tracking-wider flex items-center gap-2 border-b border-slate-100 dark:border-[#1E2533] pb-3">
              <Sliders className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400" />
              <span>Session Status</span>
            </h3>

            <div className="space-y-3 text-xs">
              <div className="flex justify-between items-center">
                <span className="text-slate-600 dark:text-slate-400">Status</span>
                <span className="font-bold text-emerald-600 dark:text-emerald-400 flex items-center gap-1.5">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
                  {sessionState?.status || 'IN_PROGRESS'}
                </span>
              </div>

              <div className="flex justify-between items-center">
                <span className="text-slate-600 dark:text-slate-400">Difficulty</span>
                <span className="font-bold text-slate-900 dark:text-slate-100">
                  L{currentDifficulty}: {difficultyInfo.name.split(' ')[0]}
                </span>
              </div>

              <div className="flex justify-between items-center">
                <span className="text-slate-600 dark:text-slate-400">Questions Answered</span>
                <span className="font-bold text-slate-900 dark:text-slate-100 font-mono">
                  {answeredCount} / {totalQuestions}
                </span>
              </div>
            </div>
          </Card>

          <Card className="p-4 space-y-3">
            <h3 className="text-xs font-bold text-slate-900 dark:text-white uppercase tracking-wider flex items-center gap-2 border-b border-slate-100 dark:border-[#1E2533] pb-2.5">
              <FileText className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400" />
              <span>Interview Structure</span>
            </h3>
            <div className="space-y-2">
              <div className="space-y-1.5">
                <div className="flex justify-between text-xs">
                  <span className="text-slate-600 dark:text-slate-400 font-medium">
                    Technical Skills (Q1–3)
                  </span>
                  <span className={`font-bold font-mono ${isSkillsPhase ? 'text-indigo-600 dark:text-indigo-400' : 'text-slate-500 dark:text-slate-400'}`}>
                    {skillsAnswered} / {SKILLS_QUESTIONS}
                  </span>
                </div>
                <div className="w-full h-2 bg-slate-200 dark:bg-[#202738] rounded-full overflow-hidden">
                  <div
                    className="h-full rounded-full transition-all duration-300"
                    style={{
                      width: `${Math.min(skillsAnswered / SKILLS_QUESTIONS, 1) * 100}%`,
                      backgroundColor: isSkillsPhase ? 'rgb(99 102 241)' : 'rgb(148 163 184)',
                    }}
                  />
                </div>
              </div>
              <div className="space-y-1.5">
                <div className="flex justify-between text-xs">
                  <span className="text-slate-600 dark:text-slate-400 font-medium">
                    Projects (Q4–6)
                  </span>
                  <span className={`font-bold font-mono ${!isSkillsPhase ? 'text-amber-600 dark:text-amber-400' : 'text-slate-500 dark:text-slate-400'}`}>
                    {projectsAnswered} / {PROJECTS_QUESTIONS}
                  </span>
                </div>
                <div className="w-full h-2 bg-slate-200 dark:bg-[#202738] rounded-full overflow-hidden">
                  <div
                    className="h-full rounded-full transition-all duration-300"
                    style={{
                      width: `${Math.min(projectsAnswered / PROJECTS_QUESTIONS, 1) * 100}%`,
                      backgroundColor: !isSkillsPhase ? 'rgb(245 158 11)' : 'rgb(148 163 184)',
                    }}
                  />
                </div>
              </div>
            </div>
          </Card>

          <Card className="p-5 text-xs text-slate-600 dark:text-slate-400 space-y-2.5 bg-slate-50/60 dark:bg-[#0E1118]">
            <span className="font-bold text-slate-900 dark:text-slate-200 uppercase tracking-wider text-[11px] block">
              Interview Guidelines
            </span>
            <ul className="space-y-1.5 list-disc list-inside text-[11px] leading-relaxed">
              <li>Explain concrete trade-offs, not just definitions.</li>
              <li>Reference specific design decisions from your projects.</li>
              <li>All answers are scored after you finish the interview.</li>
            </ul>
          </Card>
        </div>
      </div>

      <Modal
        isOpen={showEndModal}
        onClose={() => setShowEndModal(false)}
        title="Conclude Interview Session?"
        description="Ending the interview submits your recorded answers for scoring and opens your scorecard."
      >
        <div className="space-y-4">
          <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-[#0D1017] border border-slate-200 dark:border-[#202636] text-xs text-slate-600 dark:text-slate-400">
            Questions Answered:{' '}
            <span className="font-bold text-slate-900 dark:text-slate-100 font-mono">
              {answeredCount} / {totalQuestions}
            </span>
          </div>

          <div className="flex items-center justify-end gap-3 pt-2">
            <Button
              variant="outline"
              size="sm"
              disabled={isEnding}
              onClick={() => setShowEndModal(false)}
            >
              Continue Interview
            </Button>

            <Button
              variant="danger"
              size="sm"
              isLoading={isEnding}
              disabled={isEnding}
              iconLeft={LogOut}
              onClick={handleConfirmEnd}
            >
              Conclude & View Scorecard
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
