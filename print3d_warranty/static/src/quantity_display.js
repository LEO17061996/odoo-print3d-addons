import { registry } from "@web/core/registry";
import { patch } from "@web/core/utils/patch";
import { FloatField } from "@web/views/fields/float/float_field";
import { formatFloat } from "@web/views/fields/formatters";

// Số lượng và đơn giá khai min_display_digits=0 in "1" thay vì "1,00", số lẻ vẫn in đủ ("2,5").
// Odoo coi 0 là chưa đặt (`options.minDigits || precision`), nên bỏ số 0 thừa bằng trailingZeros=false.
// Trường không khai digits (đơn giá) giữ tối đa 6 chữ số lẻ như trước, không rơi về 2.
const isWholeNumberField = (field) => field && field.min_display_digits === 0;
const digitsOf = (field, digits) => digits || field.digits || [16, 6];

const formatters = registry.category("formatters");
const formatFloatDefault = formatters.get("float");
function formatFloatQuantity(value, options = {}) {
    if (isWholeNumberField(options.field)) {
        options = { ...options, digits: digitsOf(options.field, options.digits), trailingZeros: false };
    }
    return formatFloatDefault(value, options);
}
formatFloatQuantity.extractOptions = formatFloatDefault.extractOptions;
formatters.add("float", formatFloatQuantity, { force: true });

patch(FloatField.prototype, {
    get formattedValue() {
        const field = this.props.record.fields[this.props.name];
        if (!isWholeNumberField(field) || !this.props.formatNumber || this.props.humanReadable) {
            return super.formattedValue;
        }
        return formatFloat(this.value, { digits: digitsOf(field, this.props.digits), field, trailingZeros: false });
    },
});
