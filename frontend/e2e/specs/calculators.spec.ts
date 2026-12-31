import { expect, test } from '@playwright/test'
import { CalculatorsPage } from '../pages/CalculatorsPage'

test.describe('Interactive Legal Calculators (Functional + BVA Input Validation)', () => {
  test('calculates PIT (Gross 30M, 1 dependent) and formats VND with dots', async ({ page }) => {
    const calc = new CalculatorsPage(page)
    await calc.open()
    await calc.selectTab('2. Thuế TNCN & Lương Gross → Net')

    const gross = calc.pitGrossInput()
    await expect(gross).toHaveValue('30.000.000')
    await calc.calculate()

    await calc.expectResultVisible()
    await expect(calc.resultBanner).toContainText('đồng')
  })

  test('sanitizes invalid characters (letters, dots, negatives) and shows error when empty', async ({ page }) => {
    const calc = new CalculatorsPage(page)
    await calc.open()
    await calc.selectTab('2. Thuế TNCN & Lương Gross → Net')

    const gross = calc.pitGrossInput()
    // Simulate negative / letters / dot injection -> only digits survive and format cleanly
    await gross.fill('-abc15.500.000xyz')
    await expect(gross).toHaveValue('15.500.000')

    // Clearing to empty triggers client-side BVA error instead of stuck '0'
    await gross.fill('')
    await expect(gross).toHaveValue('')
    await calc.calculate()
    await calc.expectValidationError('Lương Gross')
  })

  test('calculates illegal dismissal severance, BHXH once, and inheritance', async ({ page }) => {
    const calc = new CalculatorsPage(page)
    await calc.open()

    // Tab 1: Severance
    await calc.selectTab('1. Bồi thường đuổi việc trái luật')
    await calc.calculate()
    await calc.expectResultVisible()

    // Tab 3: BHXH 1 lần
    await calc.selectTab('3. Bảo hiểm xã hội 1 lần')
    await calc.calculate()
    await calc.expectResultVisible()

    // Tab 4: Inheritance
    await calc.selectTab('4. Chia thừa kế theo pháp luật')
    await expect(calc.inheritanceEstateInput()).toHaveValue('4.000.000.000')
    await calc.calculate()
    await calc.expectResultVisible()
  })
})
