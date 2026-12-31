import { expect, Locator, Page } from '@playwright/test'
import { BasePage } from './BasePage'

export class ChatPage extends BasePage {
  readonly promptInput: Locator
  readonly sendButton: Locator
  readonly disclaimerText: Locator

  constructor(page: Page) {
    super(page)
    this.promptInput = page.getByPlaceholder(/Nhập câu hỏi/i)
    this.sendButton = page.getByRole('button', { name: 'Gửi', exact: true })
    this.disclaimerText = page.getByText(/Thông tin chỉ mang tính tham khảo/i)
  }

  async open(): Promise<void> {
    await this.gotoPath('/')
    await expect(this.promptInput).toBeVisible()
  }

  async askQuestion(question: string): Promise<void> {
    await this.promptInput.fill(question)
    await expect(this.sendButton).toBeEnabled()
    await this.sendButton.click()
  }

  async expectDisclaimerVisible(): Promise<void> {
    await expect(this.disclaimerText).toBeVisible()
  }
}
