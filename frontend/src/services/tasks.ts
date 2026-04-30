import apiClient from '../lib/axios'
import type { TaskSummary, PagedOut } from '../types'

export const tasksService = {
  list: (page = 1, pageSize = 20) =>
    apiClient
      .get<PagedOut<TaskSummary>>('/v1/tasks', { params: { page, page_size: pageSize } })
      .then((r) => r.data),
}
