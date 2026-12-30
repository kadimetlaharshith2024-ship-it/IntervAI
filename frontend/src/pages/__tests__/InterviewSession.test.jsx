import React from 'react';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import InterviewSession from '../InterviewSession';

const mockNavigate = vi.fn();

vi.mock('react-router-dom', () => ({
  useParams: () => ({ sessionId: 'test-session-123' }),
  useNavigate: () => mockNavigate,
  Link: ({ children, to }) => <a href={to}>{children}</a>,
}));

vi.mock('../../api/interview', () => ({
  getInterviewState: vi.fn(),
  submitAnswer: vi.fn(),
  endInterview: vi.fn(),
}));

import { getInterviewState, submitAnswer, endInterview } from '../../api/interview';

function makeSlot(slotPosition, overrides = {}) {
  const isSkill = slotPosition <= 3;
  return {
    question_id: `q-slot-${slotPosition}`,
    question_text: isSkill
      ? `Skill question ${slotPosition}: Explain core concepts.`
      : `Project question ${slotPosition}: Walk through your architecture.`,
    category: isSkill ? 'Fundamentals' : 'Architecture',
    difficulty: isSkill ? Math.min(slotPosition, 3) : 2,
    slot_position: slotPosition,
    slot_type: isSkill ? 'skill' : 'project',
    source: isSkill ? 'bank' : 'baseline',
    topic: isSkill ? `Topic ${slotPosition}` : null,
    target_project: isSkill ? null : `Project ${slotPosition - 3}`,
    project_identifier: isSkill ? null : `P${slotPosition - 3}`,
    status: 'UNANSWERED',
    ...overrides,
  };
}

function makeState(answeredCount) {
  const nextSlot = answeredCount < 6 ? makeSlot(answeredCount + 1) : null;
  const skillsAnswered = Math.min(answeredCount, 3);
  const projectsAnswered = Math.max(answeredCount - 3, 0);
  return {
    session_id: 'test-session-123',
    status: 'IN_PROGRESS',
    current_difficulty: 2,
    current_question: nextSlot,
    progress: {
      completed_questions: 0,
      answered_questions: answeredCount,
      skills_answered: skillsAnswered,
      projects_answered: projectsAnswered,
      total_questions: 6,
      progress_percentage: Math.round((answeredCount / 6) * 1000) / 10,
      status: 'IN_PROGRESS',
    },
    asked_questions: [1, 2, 3, 4, 5, 6].map((n) => makeSlot(n, {
      status: n <= answeredCount ? 'PENDING' : 'UNANSWERED',
    })),
  };
}

describe('InterviewSession - Phase 1 server-driven contract', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    sessionStorage.clear();
  });

  it('starts on Question 1 of 6 with empty progress bars and skill chips only', async () => {
    getInterviewState.mockResolvedValueOnce(makeState(0));

    render(<InterviewSession />);

    await waitFor(() => {
      expect(screen.getByText('Question 1 of 6')).toBeInTheDocument();
    });

    expect(screen.getByText('Skill question 1: Explain core concepts.')).toBeInTheDocument();
    expect(screen.getByText('Topic: Topic 1')).toBeInTheDocument();
    expect(screen.getByText('0 / 6 Answered')).toBeInTheDocument();
    expect(screen.getAllByText('0 / 3').length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText(/Resume-Grounded/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/preparing/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/adaptive/i)).not.toBeInTheDocument();
  });

  it('walks Question 1 through Question 6 showing Answer recorded and Finish Interview only at the end', async () => {
    getInterviewState.mockResolvedValueOnce(makeState(0));
    endInterview.mockResolvedValueOnce({ id: 'test-session-123', status: 'COMPLETED' });

    render(<InterviewSession />);

    for (let slot = 1; slot <= 6; slot += 1) {
      await waitFor(() => {
        expect(screen.getByText(`Question ${slot} of 6`)).toBeInTheDocument();
      });

      if (slot >= 4) {
        expect(screen.getByText('Resume-Grounded')).toBeInTheDocument();
        expect(screen.getByText(`Project: P${slot - 3} — Project ${slot - 3}`)).toBeInTheDocument();
      } else {
        expect(screen.queryByText('Resume-Grounded')).not.toBeInTheDocument();
      }

      const nextState = makeState(slot);
      submitAnswer.mockResolvedValueOnce({
        answer_id: `ans-${slot}`,
        question_id: `q-slot-${slot}`,
        status: 'PENDING',
        next_question: nextState.current_question,
        answered_questions: slot,
        interview_complete: slot === 6,
      });
      getInterviewState.mockResolvedValueOnce(nextState);

      fireEvent.change(screen.getByLabelText(/Your Technical Response/i), {
        target: { value: `Detailed technical answer for slot ${slot}` },
      });
      fireEvent.click(screen.getByRole('button', { name: /^Submit Answer$/i }));

      await waitFor(() => {
        expect(screen.getByText('Answer recorded')).toBeInTheDocument();
      });

      expect(submitAnswer).toHaveBeenLastCalledWith({
        question_id: `q-slot-${slot}`,
        session_id: 'test-session-123',
        candidate_answer: `Detailed technical answer for slot ${slot}`,
      });

      if (slot < 6) {
        expect(screen.queryByRole('button', { name: /Finish Interview/i })).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Next Question/i }));
      } else {
        expect(screen.getByRole('button', { name: /Finish Interview/i })).toBeInTheDocument();
      }
    }
  });

  it('clears stale drafts and offers Start a new interview on 404 without Retry loop', async () => {
    sessionStorage.setItem('intervai_draft_test-session-123_q-slot-1', 'stale draft');
    const notFoundError = new Error('Not found');
    notFoundError.status = 404;
    getInterviewState.mockRejectedValueOnce(notFoundError);

    render(<InterviewSession />);

    await waitFor(() => {
      expect(screen.getByText('Interview Session Not Found')).toBeInTheDocument();
    });

    expect(sessionStorage.getItem('intervai_draft_test-session-123_q-slot-1')).toBeNull();
    expect(screen.queryByRole('button', { name: /Retry/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Start a new interview/i }));
    expect(mockNavigate).toHaveBeenCalledWith('/interview');
  });

  it('guards against StrictMode double-mount by passing an AbortSignal and aborting the stale request', async () => {
    const signals = [];
    getInterviewState.mockImplementation((id, options) => {
      signals.push(options?.signal);
      return Promise.resolve(makeState(0));
    });

    render(
      <React.StrictMode>
        <InterviewSession />
      </React.StrictMode>
    );

    await waitFor(() => {
      expect(screen.getByText('Question 1 of 6')).toBeInTheDocument();
    });

    expect(signals.length).toBe(2);
    expect(signals[0].aborted).toBe(true);
    expect(signals[1].aborted).toBe(false);
  });
});
