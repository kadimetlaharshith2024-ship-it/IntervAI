import React from 'react';
import { render, screen, waitFor, act } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import InterviewSession from '../InterviewSession';

vi.mock('react-router-dom', () => ({
  useParams: () => ({ sessionId: 'test-session-123' }),
  useNavigate: () => vi.fn(),
  Link: ({ children, to }) => <a href={to}>{children}</a>,
}));

vi.mock('../../api/interview', () => ({
  getInterviewState: vi.fn(),
  getNextQuestion: vi.fn(),
  submitAnswer: vi.fn(),
  endInterview: vi.fn(),
  getGenerationJobStatus: vi.fn(),
}));

import { getInterviewState, getNextQuestion, getGenerationJobStatus } from '../../api/interview';

describe('InterviewSession - Phase 1.4 & Phase 1.6 Resilient UX, Single-Flight Jobs & Auto-retry', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers({ shouldAdvanceTime: true });
    sessionStorage.clear();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('renders neutral "Preparing your next question..." loading state without red timeout banner', async () => {
    getInterviewState.mockResolvedValueOnce({
      status: 'IN_PROGRESS',
      asked_questions: [],
      current_difficulty: 3,
      knowledge_gaps: [],
      progress: { completed_questions: 0 },
    });

    // Make getNextQuestion hang in progress
    getNextQuestion.mockImplementationOnce(() => new Promise(() => {}));

    render(<InterviewSession />);

    await waitFor(() => {
      expect(screen.getByText(/Preparing your next question.../i)).toBeInTheDocument();
    });

    // Should not render "Backend Generation Timeout" banner
    expect(screen.queryByText(/Backend Generation Timeout/i)).not.toBeInTheDocument();
  });

  it('automatically retries with backoff on recoverable PREPARING response and shows manual retry when exhausted', async () => {
    getInterviewState.mockResolvedValue({
      status: 'IN_PROGRESS',
      asked_questions: [],
      current_difficulty: 3,
      knowledge_gaps: [],
      progress: { completed_questions: 0 },
    });

    // 4 successive PREPARING responses without job_id (attempt 0, 1, 2, 3)
    getNextQuestion
      .mockResolvedValueOnce({ status: 'PREPARING', error_code: 'still_preparing', message: 'Still preparing' })
      .mockResolvedValueOnce({ status: 'PREPARING', error_code: 'still_preparing', message: 'Still preparing' })
      .mockResolvedValueOnce({ status: 'PREPARING', error_code: 'still_preparing', message: 'Still preparing' })
      .mockResolvedValueOnce({ status: 'PREPARING', error_code: 'still_preparing', message: 'Still preparing' });

    render(<InterviewSession />);

    // Initial call (attempt 0) triggers retry in 1s
    await waitFor(() => {
      expect(getNextQuestion).toHaveBeenCalledTimes(1);
    });

    // Advance 1s -> attempt 1
    await act(async () => {
      vi.advanceTimersByTime(1000);
    });

    await waitFor(() => {
      expect(getNextQuestion).toHaveBeenCalledTimes(2);
    });

    // Advance 2s -> attempt 2
    await act(async () => {
      vi.advanceTimersByTime(2000);
    });

    await waitFor(() => {
      expect(getNextQuestion).toHaveBeenCalledTimes(3);
    });

    // Advance 4s -> attempt 3
    await act(async () => {
      vi.advanceTimersByTime(4000);
    });

    await waitFor(() => {
      expect(getNextQuestion).toHaveBeenCalledTimes(4);
    });

    // After 3 retries (4 total calls) exhausted: manual retry button must be visible
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument();
    });

    // Still should NOT show red "Backend Generation Timeout"
    expect(screen.queryByText(/Backend Generation Timeout/i)).not.toBeInTheDocument();
  });

  it('recovers successfully after retrying and displays the generated question', async () => {
    getInterviewState.mockResolvedValue({
      status: 'IN_PROGRESS',
      asked_questions: [],
      current_difficulty: 3,
      knowledge_gaps: [],
      progress: { completed_questions: 0 },
    });

    getNextQuestion
      .mockResolvedValueOnce({ status: 'PREPARING', error_code: 'still_preparing' })
      .mockResolvedValueOnce({
        status: 'GENERATED',
        question_id: 'q-recovered-1',
        question_text: 'How do you structure microservices in FastAPI?',
        category: 'Architecture',
        difficulty: 3,
      });

    render(<InterviewSession />);

    await waitFor(() => {
      expect(getNextQuestion).toHaveBeenCalledTimes(1);
    });

    // Advance 1s
    await act(async () => {
      vi.advanceTimersByTime(1000);
    });

    await waitFor(() => {
      expect(screen.getByText('How do you structure microservices in FastAPI?')).toBeInTheDocument();
    });
  });

  it('Phase 1.6: hides previous question and evaluation cards during PREPARING and shows elapsed seconds', async () => {
    // Session state has 1 evaluated question
    getInterviewState.mockResolvedValue({
      status: 'IN_PROGRESS',
      asked_questions: [
        {
          question_id: 'q-prev-1',
          question_text: 'Explain ASGI event loop mechanics in Python.',
          category: 'Architecture',
          difficulty: 3,
          status: 'EVALUATED',
          latest_score: 88,
          latest_feedback_summary: 'Comprehensive explanation of asyncio coroutines.',
        },
      ],
      current_difficulty: 3,
      knowledge_gaps: [],
      progress: { completed_questions: 1 },
    });

    // Next question hangs in PREPARING
    let resolveNextQuestion;
    getNextQuestion.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveNextQuestion = resolve;
        })
    );

    render(<InterviewSession />);

    // Initially evaluated question is visible
    await waitFor(() => {
      expect(screen.getByText('Explain ASGI event loop mechanics in Python.')).toBeInTheDocument();
      expect(screen.getByText('Comprehensive explanation of asyncio coroutines.')).toBeInTheDocument();
    });

    // Click "Next Adaptive Question"
    const nextBtn = screen.getByRole('button', { name: /Next Adaptive Question/i });
    await act(async () => {
      nextBtn.click();
    });

    // While waiting for next question (isGeneratingQuestion = true / PREPARING):
    // 1. Previous question card must be HIDDEN
    expect(screen.queryByText('Explain ASGI event loop mechanics in Python.')).not.toBeInTheDocument();
    // 2. Evaluation card must be HIDDEN
    expect(screen.queryByText('Comprehensive explanation of asyncio coroutines.')).not.toBeInTheDocument();
    // 3. Elapsed seconds are displayed
    expect(screen.getByTestId('elapsed-seconds')).toBeInTheDocument();

    // Now resolve next-question with PREPARING and job_id
    await act(async () => {
      resolveNextQuestion({
        status: 'PREPARING',
        job_id: 'job-phase16-abc',
        elapsed_seconds: 12,
      });
    });

    // Still in PREPARING (polling job):
    // Cards remain hidden
    expect(screen.queryByText('Explain ASGI event loop mechanics in Python.')).not.toBeInTheDocument();
    expect(screen.queryByText('Comprehensive explanation of asyncio coroutines.')).not.toBeInTheDocument();
    expect(screen.getByTestId('elapsed-seconds')).toBeInTheDocument();
  });

  it('Phase 1.6: polls getGenerationJobStatus and recovers question once COMPLETED', async () => {
    getInterviewState.mockResolvedValue({
      status: 'IN_PROGRESS',
      asked_questions: [],
      current_difficulty: 3,
      knowledge_gaps: [],
      progress: { completed_questions: 0 },
    });

    getNextQuestion.mockResolvedValueOnce({
      status: 'PREPARING',
      job_id: 'job-phase16-poll',
      elapsed_seconds: 2,
    });

    getGenerationJobStatus
      .mockResolvedValueOnce({
        job_id: 'job-phase16-poll',
        status: 'RUNNING',
        elapsed_seconds: 4,
      })
      .mockResolvedValueOnce({
        job_id: 'job-phase16-poll',
        status: 'COMPLETED',
        elapsed_seconds: 6,
        question: {
          status: 'GENERATED',
          question_id: 'q-polled-success',
          question_text: 'Explain zero-downtime schema migrations in PostgreSQL.',
          category: 'Database Systems',
          difficulty: 4,
        },
      });

    render(<InterviewSession />);

    await waitFor(() => {
      expect(getNextQuestion).toHaveBeenCalledTimes(1);
    });

    // Advance 1500ms for first job status poll
    await act(async () => {
      vi.advanceTimersByTime(1500);
    });

    await waitFor(() => {
      expect(getGenerationJobStatus).toHaveBeenCalledWith('test-session-123', 'job-phase16-poll');
    });

    // Advance 1500ms for second poll (COMPLETED)
    await act(async () => {
      vi.advanceTimersByTime(1500);
    });

    await waitFor(() => {
      expect(screen.getByText('Explain zero-downtime schema migrations in PostgreSQL.')).toBeInTheDocument();
    });

    // Loading indicator gone
    expect(screen.queryByTestId('preparing-card')).not.toBeInTheDocument();
  });

  it('Phase 1.6: keeps cards hidden and shows elapsed seconds when retries are exhausted in PREPARING', async () => {
    getInterviewState.mockResolvedValue({
      status: 'IN_PROGRESS',
      asked_questions: [
        {
          question_id: 'q-prev-2',
          question_text: 'How do you tune TCP keepalive in high-throughput proxies?',
          category: 'Networking',
          difficulty: 4,
          status: 'EVALUATED',
          latest_score: 92,
          latest_feedback_summary: 'Detailed explanation of socket buffers.',
        },
      ],
      current_difficulty: 4,
      knowledge_gaps: [],
      progress: { completed_questions: 1 },
    });

    // Exhaust retries on PREPARING without job_id
    getNextQuestion
      .mockResolvedValueOnce({ status: 'PREPARING', error_code: 'still_preparing' })
      .mockResolvedValueOnce({ status: 'PREPARING', error_code: 'still_preparing' })
      .mockResolvedValueOnce({ status: 'PREPARING', error_code: 'still_preparing' })
      .mockResolvedValueOnce({ status: 'PREPARING', error_code: 'still_preparing' });

    render(<InterviewSession />);

    // Click next question
    await waitFor(() => {
      expect(screen.getByText('How do you tune TCP keepalive in high-throughput proxies?')).toBeInTheDocument();
    });

    const nextBtn = screen.getByRole('button', { name: /Next Adaptive Question/i });
    await act(async () => {
      nextBtn.click();
    });

    // Advance timers through all 3 retries (1s, 2s, 4s)
    await act(async () => {
      vi.advanceTimersByTime(1000);
    });
    await act(async () => {
      vi.advanceTimersByTime(2000);
    });
    await act(async () => {
      vi.advanceTimersByTime(4000);
    });

    // Retries exhausted: questionError.isPreparing is true
    await waitFor(() => {
      expect(screen.getByTestId('question-error-banner')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument();
    });

    // CRITICAL REQUIREMENT: Previous question and evaluation cards MUST STILL BE HIDDEN
    expect(screen.queryByText('How do you tune TCP keepalive in high-throughput proxies?')).not.toBeInTheDocument();
    expect(screen.queryByText('Detailed explanation of socket buffers.')).not.toBeInTheDocument();

    // Elapsed seconds must be present in the banner
    expect(screen.getByTestId('elapsed-seconds')).toBeInTheDocument();
  });
});

