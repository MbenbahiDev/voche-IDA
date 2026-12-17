import { apiClient } from '../lib/apiClient';
import { REQUESTS } from '../lib/api';
import type { PrivateLink } from '../lib/privateLinks';
import type {
  AnswerDecision, DemandNumbers, FeedbackSummary, MarketRequest, MyAnswer, RequestAnswer, RequestFields,
  RequestFilters, RequestPage, ReviewDecision,
} from '../types/requests';

const multipart = { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 60000 };

export interface NewAnswer {
  pitch_text: string;
  availability?: string;
  files: File[];
}

export const requestService = {
  /** The marketplace: Requests open to the member's audience. */
  list: async (filters: RequestFilters): Promise<RequestPage> => {
    const params = Object.fromEntries(Object.entries(filters).filter(([, value]) => value !== undefined && value !== ''));
    const response = await apiClient.get(REQUESTS.LIST, { params });
    return response.data;
  },

  /** Every Request the member posted, drafts included. */
  mine: async (): Promise<MarketRequest[]> => (await apiClient.get(REQUESTS.MINE)).data,

  get: async (id: string): Promise<MarketRequest> => (await apiClient.get(REQUESTS.BY_ID(id))).data,

  create: async (fields: RequestFields): Promise<MarketRequest> => (await apiClient.post(REQUESTS.LIST, fields)).data,

  update: async (id: string, fields: RequestFields): Promise<MarketRequest> =>
    (await apiClient.put(REQUESTS.BY_ID(id), fields)).data,

  deleteDraft: async (id: string): Promise<void> => {
    await apiClient.delete(REQUESTS.BY_ID(id));
  },

  /** To the Security check, or straight to the marketplace. */
  submit: async (id: string): Promise<MarketRequest> => (await apiClient.post(REQUESTS.SUBMIT(id))).data,

  cancel: async (id: string): Promise<MarketRequest> => (await apiClient.post(REQUESTS.CANCEL(id))).data,

  close: async (id: string): Promise<MarketRequest> => (await apiClient.post(REQUESTS.CLOSE(id))).data,

  /** For the VOCHE Team. */
  reviewQueue: async (): Promise<MarketRequest[]> => (await apiClient.get(REQUESTS.REVIEW_QUEUE)).data,

  review: async (id: string, decision: ReviewDecision, note: string): Promise<MarketRequest> =>
    (await apiClient.post(REQUESTS.REVIEW(id), { decision, note })).data,

  /** For the VOCHE Team: what is asked for and offered, with no names. */
  demand: async (days: number): Promise<DemandNumbers> =>
    (await apiClient.get(REQUESTS.DEMAND, { params: { days } })).data,

  // ------------------------------------------------------------------
  // Answers
  // ------------------------------------------------------------------
  answer: async (id: string, answer: NewAnswer): Promise<RequestAnswer> => {
    const data = new FormData();
    data.append('pitch_text', answer.pitch_text);
    if (answer.availability?.trim()) data.append('availability', answer.availability.trim());
    answer.files.forEach(file => data.append('files', file));
    return (await apiClient.post(REQUESTS.ANSWERS(id), data, multipart)).data;
  },

  /** For the author and the VOCHE Team. */
  answers: async (id: string): Promise<RequestAnswer[]> => (await apiClient.get(REQUESTS.ANSWERS(id))).data,

  myAnswers: async (): Promise<MyAnswer[]> => (await apiClient.get(REQUESTS.MY_ANSWERS)).data,

  decide: async (id: string, answerId: string, decision: AnswerDecision): Promise<RequestAnswer> =>
    (await apiClient.post(REQUESTS.DECIDE(id, answerId), { decision })).data,

  withdraw: async (id: string, answerId: string): Promise<RequestAnswer> =>
    (await apiClient.post(REQUESTS.WITHDRAW(id, answerId))).data,

  suggest: async (id: string, answerId: string): Promise<RequestAnswer> =>
    (await apiClient.post(REQUESTS.SUGGEST(id, answerId))).data,

  /** A link to an attached file that works for a few minutes. */
  answerFileLink: async (id: string, answerId: string, fileId: string, download = false): Promise<PrivateLink> =>
    (await apiClient.get(REQUESTS.ANSWER_FILE(id, answerId, fileId), { params: { download } })).data,

  // ------------------------------------------------------------------
  // Ratings
  // ------------------------------------------------------------------
  feedback: async (id: string): Promise<FeedbackSummary> => (await apiClient.get(REQUESTS.FEEDBACK(id))).data,

  rate: async (id: string, toUserId: string, rating: number, comment?: string): Promise<FeedbackSummary> =>
    (await apiClient.post(REQUESTS.FEEDBACK(id), { to_user_id: toUserId, rating, comment: comment?.trim() || null })).data,
};

export default requestService;
