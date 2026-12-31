import { expect, Page } from '@playwright/test'

export class BasePage {
  constructor(protected readonly page: Page) {}

  async gotoPath(path: string): Promise<void> {
    await this.page.goto(path, { waitUntil: 'domcontentloaded' })
  }

  async expectUrlContains(fragment: string): Promise<void> {
    await expect(this.page).toHaveURL(new RegExp(fragment))
  }
}
