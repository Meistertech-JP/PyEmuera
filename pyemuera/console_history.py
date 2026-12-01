"""History operations suppress argument evaluation before touching Console."""

from .expr import integer


def execute(vm, spec, arg):
    console = vm.console
    if console.skip_print:
        return True
    if spec['name'] == 'CLEARLINE':
        count = integer(vm.eval(arg))
        count = ((count + (1 << 31)) & 0xffffffff) - (1 << 31)
        console.clear_lines(count, preserve_current=True)
    else:
        console.print_temporary_line(vm.format(arg))
    return True


def execute_direct(vm, spec, arg):
    console = vm.console
    if console.skip_print:
        return True
    if spec['name'] == 'CLEARLINE':
        console.clear_lines(integer(vm.eval(arg)))
    else:
        console.reuse_line(vm.format(arg))
    return True
