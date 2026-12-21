import { fireEvent, screen, within } from '@testing-library/react'

/** Open a custom Select (combobox) and click the option with the matching label. */
export function selectOption(trigger: HTMLElement, optionName: string | RegExp): void {
  fireEvent.click(trigger)
  fireEvent.click(screen.getByRole('option', { name: optionName }))
}

export function selectWithin(
  container: HTMLElement,
  label: string,
  optionName: string | RegExp,
): void {
  selectOption(within(container).getByRole('combobox', { name: label }), optionName)
}
