import { Children, isValidElement } from 'react';
import type { ReactNode } from 'react';
import * as Select from '@radix-ui/react-select';
import { ChevronDown, ChevronUp } from 'lucide-react';
import s from './SelectField.module.css';

const emptyOption = ':empty-option:';
const itemValue = (value?: string) => value === '' ? emptyOption : value;

interface OptionProps {
  value: string;
  disabled?: boolean;
  children: ReactNode;
}

interface SelectFieldProps {
  'aria-label'?: string;
  value?: string;
  onValueChange?: (value: string) => void;
  disabled?: boolean;
  name?: string;
  children: ReactNode;
}

export default function SelectField({ 'aria-label': label, value, onValueChange, disabled, name, children }: SelectFieldProps) {
  return <Select.Root value={itemValue(value)} disabled={disabled} name={name}
    onValueChange={(next) => onValueChange?.(next === emptyOption ? '' : next)}>
    <Select.Trigger className={s.trigger} aria-label={label}>
      <span className={s.value}><Select.Value /></span>
      <Select.Icon asChild><ChevronDown size={15} aria-hidden="true" /></Select.Icon>
    </Select.Trigger>
    <Select.Portal>
      <Select.Content className={s.menu} position="popper" align="start" sideOffset={5} collisionPadding={10}>
        <Select.ScrollUpButton className={s.scrollButton}><ChevronUp size={14} aria-hidden="true" /></Select.ScrollUpButton>
        <Select.Viewport className={s.options}>
          {Children.map(children, (child) => {
            if (!isValidElement<OptionProps>(child) || child.type !== 'option') return null;
            const { value, disabled, children } = child.props;
            return <Select.Item className={s.option} value={value === '' ? emptyOption : value} disabled={disabled}>
              <Select.ItemText>{children}</Select.ItemText>
            </Select.Item>;
          })}
        </Select.Viewport>
        <Select.ScrollDownButton className={s.scrollButton}><ChevronDown size={14} aria-hidden="true" /></Select.ScrollDownButton>
      </Select.Content>
    </Select.Portal>
  </Select.Root>;
}
