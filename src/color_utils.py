from colorama import Style


def colorize(text: str, color: str = '', style: str = '') -> str:
    '''
    Returns the text with the color and style specified.

    Parameters:
        text (str): The text to be colored.
        color (str): The color to be applied (e.g.: Fore.RED, Fore.GREEN).
        style (str): The style to be applied (e.g.: Style.BRIGHT, Style.DIM).

    Returns:
        str: The text formatted with the color and style.
    '''
    return f'{style}{color}{text}{Style.RESET_ALL}'
