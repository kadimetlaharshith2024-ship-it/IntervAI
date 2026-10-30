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
}));

import { getInterviewState, getNextQuestion } from '../../api/interview';

describe('InterviewSession - Phase 1.4 Resilient UX & Auto-retry', () => {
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

    // 4 successive PREPARING responses (attempt 0, 1, 2, 3)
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
});
