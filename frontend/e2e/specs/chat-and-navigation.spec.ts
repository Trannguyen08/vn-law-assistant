import { expect, test } from '@playwright/test'
import { ChatPage } from '../pages/ChatPage'
import { LegalUpdatesPage } from '../pages/LegalUpdatesPage'

test.describe('Client Portal Chat RAG & Public Navigation', () => {
  test('renders chat page with legal disclaimer and handles out-of-scope query safely', async ({ page }) => {
    const chat = new ChatPage(page)
    await chat.open()
    await chat.expectDisclaimerVisible()

    await chat.askQuestion('Cách nấu phở bò Hà Nội ngon nhất là gì?')
    await expect(
      page.getByText(/không tìm thấy căn cứ pháp lý|chỉ hỗ trợ tra cứu|chưa có dữ liệu văn bản pháp luật/i).first(),
    ).toBeVisible({
      timeout: 15_000,
    })
  })

  test('navigates across Legal Updates, Diff, and Contract Scanner pages cleanly', async ({ page }) => {
    const updates = new LegalUpdatesPage(page)
    await updates.open()
    await updates.selectCategory('Dự thảo lấy ý kiến')
    await updates.search('Lao động')

    await page.goto('/tools/diff', { waitUntil: 'domcontentloaded' })
    await expect(page.getByText(/So sánh/i).first()).toBeVisible()

    await page.goto('/tools/contract-scan', { waitUntil: 'domcontentloaded' })
    await expect(page.getByText(/Hợp đồng/i).first()).toBeVisible()
  })
})
